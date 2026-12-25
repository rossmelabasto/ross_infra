# Checks warn without blocking: they describe a state that is allowed but worth a look.

check "addresses_are_proxied" {
  assert {
    condition = length(setsubtract(
      [for key, r in var.records : key if contains(["A", "AAAA"], r.type) && !r.proxied],
      var.dns_only_addresses,
    )) == 0
    error_message = "An A or AAAA record shows its address without being listed in dns_only_addresses."
  }
}

check "dmarc_is_published" {
  assert {
    condition = anytrue([
      for r in var.records :
      r.type == "TXT" && r.name == "_dmarc.${var.zone_name}" && strcontains(r.content, "v=DMARC1")
    ])
    error_message = "The zone has no DMARC record, so anyone can send mail in its name."
  }
}
