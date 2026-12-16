# S3 bucket for images.
# Bucket names must be unique across ALL AWS accounts and may use only lowercase
# letters, numbers, dots and hyphens (no underscores). bucket_prefix lets AWS add a
# random suffix, so the name is always unique, e.g. logsenseai-images-20261215...
resource "aws_s3_bucket" "my_images" {
  bucket_prefix = "logsenseai-images-"

  tags = {
    Name        = "logsenseai-images"
    Environment = "Dev"
  }
}

output "images_bucket" {
  value = aws_s3_bucket.my_images.bucket
}
