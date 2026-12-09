# La pagina se sirve por HTTPS desde CloudFront; el bucket es privado (solo CloudFront lo lee).
resource "aws_cloudfront_origin_access_control" "front" {
  name                              = "${local.name}-front-oac"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_distribution" "front" {
  lifecycle {
    prevent_destroy = true
  }

  enabled             = true
  is_ipv6_enabled     = true
  default_root_object = "index.html"
  comment             = "${local.name} asistente interno"
  price_class         = "PriceClass_100"

  origin {
    domain_name              = aws_s3_bucket.front.bucket_regional_domain_name
    origin_id                = "s3-front"
    origin_access_control_id = aws_cloudfront_origin_access_control.front.id
  }

  default_cache_behavior {
    target_origin_id       = "s3-front"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    compress               = true
    cache_policy_id        = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad" # CachingDisabled: son dos archivos y cambian
    # Cabeceras de seguridad gestionadas por AWS (HSTS, nosniff, X-Frame-Options...)
    response_headers_policy_id = "67f7725c-6f97-4210-82d7-5512b31e9d03"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true # con el certificado por defecto AWS fija la version minima de TLS
  }

  tags = merge(local.common_tags, { Name = "${local.name}-front-cf" })
}

data "aws_iam_policy_document" "front" {
  statement {
    sid       = "SoloCloudFront"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.front.arn}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.front.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "front" {
  lifecycle {
    prevent_destroy = true
  }

  bucket     = aws_s3_bucket.front.id
  policy     = data.aws_iam_policy_document.front.json
  depends_on = [aws_s3_bucket_public_access_block.front]
}
