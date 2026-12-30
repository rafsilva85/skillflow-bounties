terraform {
  required_version = ">= 1.8, < 2.0"
}

# The built-in provider assigns the ID at apply time.
resource "terraform_data" "receipt" {
  input = "sample"

  lifecycle {
    postcondition {
      condition     = length(self.id) > 0
      error_message = "Receipt ID must not be empty."
    }
  }
}
