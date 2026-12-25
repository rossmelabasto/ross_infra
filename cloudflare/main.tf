resource "cloudflare_dns_record" "this" {
  for_each = var.records

  zone_id  = var.zone_id
  type     = each.value.type
  name     = each.value.name
  content  = each.value.content
  proxied  = each.value.proxied
  ttl      = each.value.ttl
  priority = each.value.priority
  comment  = each.value.comment

  lifecycle {
    prevent_destroy = true
  }
}

import {
  for_each = { for key, r in var.records : key => r.id if r.id != null }
  to       = cloudflare_dns_record.this[each.key]
  id       = "${var.zone_id}/${each.value}"
}

resource "cloudflare_zone_setting" "this" {
  for_each = var.settings

  zone_id    = var.zone_id
  setting_id = each.key
  value      = each.value

  lifecycle {
    prevent_destroy = true
  }
}

import {
  for_each = var.settings
  to       = cloudflare_zone_setting.this[each.key]
  id       = "${var.zone_id}/${each.key}"
}
