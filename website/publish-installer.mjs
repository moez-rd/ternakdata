// Copies the installer, the files it downloads and the restore scripts into the built site
// (website/build).
// scripts/install.sh and install.ps1 fetch the second group from <site>/install/, by these names.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const build = join(root, "website", "build");

const files = {
  "install.sh": "scripts/install.sh",
  "install.ps1": "scripts/install.ps1",
  "restore.sh": "scripts/restore.sh",
  "restore.ps1": "scripts/restore.ps1",
  "install/compose.yaml": "compose.yaml",
  "install/example-shop.yaml": "examples/source-postgres/compose.yaml",
  "install/example-keycloak.yaml": "examples/idp-keycloak/compose.yaml",
  // No leading dot: static hosts may hide dotfiles.
  "install/env.example": ".env.example",
  "install/setup-env.sh": "scripts/setup-env.sh",
  "install/setup-env.ps1": "scripts/setup-env.ps1",
};

for (const [target, source] of Object.entries(files)) {
  mkdirSync(dirname(join(build, target)), { recursive: true });
  copyFileSync(join(root, source), join(build, target));
}
