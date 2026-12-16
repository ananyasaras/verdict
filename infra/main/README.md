Terraform root module (empty until M2). State is local, outside the repo, at ~/.verdict-state/main.tfstate.
The first real resource adds: terraform { backend "local" { path = "~/.verdict-state/main.tfstate" } }
(Use an absolute path; Terraform does not expand "~".)
