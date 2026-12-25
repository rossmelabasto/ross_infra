terraform {
  # import blocks with for_each need 1.7, and cross-variable validation needs 1.9.
  required_version = ">= 1.9"

  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 5.30"
    }
  }
}

# The token comes from CLOUDFLARE_API_TOKEN, so it never reaches a file or the state.
provider "cloudflare" {}
