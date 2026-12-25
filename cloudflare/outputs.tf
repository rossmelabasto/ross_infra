output "record_count" {
  description = "Records under code, by type."
  value       = { for type, names in { for r in var.records : r.type => r.name... } : type => length(names) }
}
