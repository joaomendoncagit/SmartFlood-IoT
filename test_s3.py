import boto3

s3 = boto3.client("s3", region_name="eu-west-2")

response = s3.list_objects_v2(
    Bucket="smartflood-data-eu-west-2"
)

for obj in response.get("Contents", []):
    print(obj["Key"])