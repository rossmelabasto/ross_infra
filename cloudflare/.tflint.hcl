plugin "terraform" {
  enabled = true
  preset  = "all"
}

# One small root module: a file per concern reads better than the standard layout.
rule "terraform_standard_module_structure" {
  enabled = false
}
