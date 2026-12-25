variable "zone_id" {
  description = "Cloudflare zone identifier."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-f]{32}$", var.zone_id))
    error_message = "zone_id must be 32 hexadecimal characters."
  }
}

variable "zone_name" {
  description = "Domain of the zone, such as example.com."
  type        = string
}

variable "records" {
  description = "DNS records by a stable key. With an id, the existing record is imported; without one, it is created."
  type = map(object({
    id       = optional(string)
    type     = string
    name     = string
    content  = string
    proxied  = optional(bool, false)
    ttl      = optional(number, 1)
    priority = optional(number)
    comment  = optional(string)
  }))

  validation {
    condition = alltrue([
      for r in var.records : r.name == var.zone_name || endswith(r.name, ".${var.zone_name}")
    ])
    error_message = "Use full names: Cloudflare returns them, and a short name would show as a change on every plan."
  }

  validation {
    condition     = alltrue([for r in var.records : r.ttl == 1 if r.proxied])
    error_message = "Proxied records only accept the automatic TTL, 1."
  }

  validation {
    condition = alltrue([
      for r in var.records : r.proxied if endswith(r.content, ".cfargotunnel.com")
    ])
    error_message = "A record that points to a Cloudflare Tunnel only works when it is proxied."
  }

  validation {
    condition = alltrue([
      for r in var.records :
      length([for other in var.records : other if other.name == r.name]) == 1
      if r.type == "CNAME"
    ])
    error_message = "A name with a CNAME cannot have other records."
  }
}

variable "settings" {
  description = "Zone settings to import and keep. Limited to ones that cannot cut access to a service by themselves."
  type        = map(string)
  default     = {}

  validation {
    condition = length(setsubtract(keys(var.settings), [
      "automatic_https_rewrites", "brotli", "early_hints", "http3", "min_tls_version",
    ])) == 0
    error_message = "This setting is not on the low-risk list. Add it there on purpose, in its own review."
  }
}

variable "dns_only_addresses" {
  description = "Keys of A and AAAA records that show their address on purpose."
  type        = set(string)
  default     = []
}
