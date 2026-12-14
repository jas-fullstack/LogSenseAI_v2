import os

# boto3 needs a region to create a client; tests never call real AWS.
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-southeast-2")
