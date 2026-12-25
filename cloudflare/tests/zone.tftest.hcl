mock_provider "cloudflare" {}

variables {
  zone_id   = "00000000000000000000000000000000"
  zone_name = "example.com"

  records = {
    cname_www = {
      type    = "CNAME"
      name    = "www.example.com"
      content = "example.pages.dev"
      proxied = true
    }
    txt__dmarc = {
      type    = "TXT"
      name    = "_dmarc.example.com"
      content = "\"v=DMARC1; p=none;\""
    }
  }
}

run "keeps_every_field" {
  command = plan

  assert {
    condition = (
      cloudflare_dns_record.this["cname_www"].name == "www.example.com" &&
      cloudflare_dns_record.this["cname_www"].proxied &&
      cloudflare_dns_record.this["cname_www"].ttl == 1
    )
    error_message = "The record does not match its variables."
  }

  assert {
    condition     = output.record_count == { CNAME = 1, TXT = 1 }
    error_message = "record_count must count records by type."
  }
}

run "rejects_short_names" {
  command = plan
  variables {
    records = { a = { type = "TXT", name = "www", content = "x" } }
  }
  expect_failures = [var.records]
}

run "rejects_a_ttl_on_proxied_records" {
  command = plan
  variables {
    records = {
      a = { type = "A", name = "example.com", content = "192.0.2.1", proxied = true, ttl = 300 }
    }
  }
  expect_failures = [var.records]
}

run "rejects_a_tunnel_without_proxy" {
  command = plan
  variables {
    records = {
      a = { type = "CNAME", name = "app.example.com", content = "x.cfargotunnel.com" }
    }
  }
  expect_failures = [var.records]
}

run "rejects_a_cname_next_to_other_records" {
  command = plan
  variables {
    records = {
      a = { type = "CNAME", name = "www.example.com", content = "example.org" }
      b = { type = "TXT", name = "www.example.com", content = "x" }
    }
  }
  expect_failures = [var.records]
}

run "rejects_settings_off_the_list" {
  command = plan
  variables {
    settings = { ssl = "off" }
  }
  expect_failures = [var.settings]
}

run "warns_about_an_exposed_address" {
  command = plan
  variables {
    records = {
      a = { type = "A", name = "api.example.com", content = "198.51.100.4" }
      b = { type = "TXT", name = "_dmarc.example.com", content = "v=DMARC1; p=none;" }
    }
  }
  expect_failures = [check.addresses_are_proxied]
}

run "accepts_an_address_shown_on_purpose" {
  command = plan
  variables {
    records = {
      a = { type = "A", name = "api.example.com", content = "198.51.100.4" }
      b = { type = "TXT", name = "_dmarc.example.com", content = "v=DMARC1; p=none;" }
    }
    dns_only_addresses = ["a"]
  }
}
