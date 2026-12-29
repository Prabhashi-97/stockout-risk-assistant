"""Emit the SageMaker Pipelines definition for one release."""

import json
import sys


(
    bucket, dataset_uri, training_image, serving_image, job_role,
    package_group, version, training_type, evaluation_type, serving_type,
) = sys.argv[1:]

model_uri = {"Get": "Steps.TrainModel.ModelArtifacts.S3ModelArtifacts"}
report_prefix = {
    "Std:Join": {
        "On": "/",
        "Values": [f"s3://{bucket}/evaluation-output", {"Get": "Execution.PipelineExecutionId"}],
    }
}
report_uri = {
    "Std:Join": {
        "On": "/",
        "Values": [*report_prefix["Std:Join"]["Values"], "evaluation.json"],
    }
}

training = {
    "Name": "TrainModel",
    "Type": "Training",
    "Arguments": {
        "RoleArn": job_role,
        "AlgorithmSpecification": {"TrainingImage": training_image, "TrainingInputMode": "File"},
        "InputDataConfig": [{
            "ChannelName": "train",
            "DataSource": {"S3DataSource": {
                "S3DataType": "S3Prefix",
                "S3Uri": dataset_uri,
                "S3DataDistributionType": "FullyReplicated",
            }},
        }],
        "OutputDataConfig": {"S3OutputPath": f"s3://{bucket}/training-output"},
        "ResourceConfig": {"InstanceType": training_type, "InstanceCount": 1, "VolumeSizeInGB": 10},
        "StoppingCondition": {"MaxRuntimeInSeconds": 900},
        "Environment": {
            "PROJECT_MODEL_VERSION": version,
            "PROJECT_EVALUATE_SEPARATELY": "true",
        },
        "EnableNetworkIsolation": True,
    },
}


def processing_input(name, uri):
    return {
        "InputName": name,
        "S3Input": {
            "S3Uri": uri,
            "LocalPath": f"/opt/ml/processing/{name}",
            "S3DataType": "S3Prefix",
            "S3InputMode": "File",
            "S3DataDistributionType": "FullyReplicated",
        },
    }


if training_type == "processing":
    # The account has no training job quota, so train in a processing job instead.
    model_prefix = {
        "Std:Join": {
            "On": "/",
            "Values": [f"s3://{bucket}/training-output", {"Get": "Execution.PipelineExecutionId"}],
        }
    }
    model_uri = {
        "Std:Join": {"On": "/", "Values": [*model_prefix["Std:Join"]["Values"], "model.tar.gz"]}
    }
    training = {
        "Name": "TrainModel",
        "Type": "Processing",
        "Arguments": {
            "RoleArn": job_role,
            "AppSpecification": {
                "ImageUri": training_image,
                "ContainerEntrypoint": ["python", "/opt/program/train.py"],
            },
            "Environment": {
                "PROJECT_MODEL_VERSION": version,
                "PROJECT_DATA_PATH": "/opt/ml/processing/data/stock_items.csv",
                "PROJECT_MODEL_DIR": "/tmp/model",
                "PROJECT_MODEL_ARCHIVE": "/opt/ml/processing/model/model.tar.gz",
            },
            "ProcessingInputs": [processing_input("data", dataset_uri)],
            "ProcessingResources": {
                "ClusterConfig": {"InstanceCount": 1, "InstanceType": evaluation_type, "VolumeSizeInGB": 10}
            },
            "ProcessingOutputConfig": {"Outputs": [{
                "OutputName": "model",
                "S3Output": {
                    "S3Uri": model_prefix,
                    "LocalPath": "/opt/ml/processing/model",
                    "S3UploadMode": "EndOfJob",
                },
            }]},
            "NetworkConfig": {"EnableNetworkIsolation": True},
            "StoppingCondition": {"MaxRuntimeInSeconds": 900},
        },
    }

evaluation = {
    "Name": "EvaluateModel",
    "Type": "Processing",
    "DependsOn": ["TrainModel"],
    "PropertyFiles": [{
        "PropertyFileName": "EvaluationReport",
        "OutputName": "evaluation",
        "FilePath": "evaluation.json",
    }],
    "Arguments": {
        "RoleArn": job_role,
        "AppSpecification": {
            "ImageUri": training_image,
            "ContainerEntrypoint": ["python", "/opt/program/evaluate.py"],
            "ContainerArguments": [
                "--model", "/opt/ml/processing/model/model.tar.gz",
                "--data", "/opt/ml/processing/data/stock_items.csv",
                "--report", "/opt/ml/processing/evaluation/evaluation.json",
            ],
        },
        "ProcessingInputs": [processing_input("model", model_uri), processing_input("data", dataset_uri)],
        "ProcessingResources": {
            "ClusterConfig": {"InstanceCount": 1, "InstanceType": evaluation_type, "VolumeSizeInGB": 10}
        },
        "ProcessingOutputConfig": {"Outputs": [{
            "OutputName": "evaluation",
            "S3Output": {
                "S3Uri": report_prefix,
                "LocalPath": "/opt/ml/processing/evaluation",
                "S3UploadMode": "EndOfJob",
            },
        }]},
        "NetworkConfig": {"EnableNetworkIsolation": True},
        "StoppingCondition": {"MaxRuntimeInSeconds": 900},
    },
}
register = {
    "Name": "RegisterCandidate",
    "Type": "RegisterModel",
    "Arguments": {
        "ModelPackageGroupName": package_group,
        "ModelPackageDescription": f"Project pipeline release {version}",
        "ModelApprovalStatus": "PendingManualApproval",
        "SkipModelValidation": "All",
        "CustomerMetadataProperties": {"ReleaseVersion": version},
        "InferenceSpecification": {
            "Containers": [{"Image": serving_image, "ModelDataUrl": model_uri}],
            "SupportedContentTypes": ["application/json"],
            "SupportedResponseMIMETypes": ["application/json"],
            "SupportedRealtimeInferenceInstanceTypes": [serving_type],
        },
        "ModelMetrics": {"ModelQuality": {
            "Statistics": {"ContentType": "application/json", "S3Uri": report_uri},
        }},
    },
}


def metric_at_least(metric, parameter):
    return {
        "Type": "GreaterThanOrEqualTo",
        "LeftValue": {"Std:JsonGet": {
            "PropertyFile": {"Get": "Steps.EvaluateModel.PropertyFiles.EvaluationReport"},
            "Path": f"binary_classification_metrics.{metric}.value",
        }},
        "RightValue": {"Get": f"Parameters.{parameter}"},
    }


# Every condition must hold before the model is registered.
gate = {
    "Name": "CheckModelQuality",
    "Type": "Condition",
    "Arguments": {
        "Conditions": [
            metric_at_least("high_risk_recall", "MinimumHighRiskRecall"),
            metric_at_least("high_risk_precision", "MinimumHighRiskPrecision"),
        ],
        "IfSteps": [register],
        "ElseSteps": [{
            "Name": "RejectBelowThreshold",
            "Type": "Fail",
            "Arguments": {"ErrorMessage": "Model rejected: high-risk recall or precision is below the limit."},
        }],
    },
}

print(json.dumps({
    "Version": "2020-12-01",
    "Parameters": [
        {
            "Name": "MinimumHighRiskRecall",
            "Type": "Float",
            "DefaultValue": 0.80,
            "Description": "Share of real stock-outs the model must catch.",
        },
        {
            "Name": "MinimumHighRiskPrecision",
            "Type": "Float",
            "DefaultValue": 0.60,
            "Description": "Share of high-risk warnings that must be correct.",
        },
    ],
    "Steps": [training, evaluation, gate],
}, indent=2))
