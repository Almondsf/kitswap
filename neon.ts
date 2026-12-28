import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  // Neon's connection strings go to their own file, never .env: local development
  // uses the Postgres on the developer's PC. .env.neon is gitignored; its values are
  // copied into `fly secrets` for the hosted app.
  envFiles: [".env.neon"],
  // Declare your Neon services here
  auth: false,
  // Branch policy: per-branch tuning
  branch: (branch) => {
    if (branch.isDefault) {
      // Default branch: no overrides, uses project defaults
      return {};
    }
    if (!branch.exists) {
      // New non-default branches: auto-expire
      // Run `neon checkout <name>` to create a new branch with these settings
      return { ttl: "7d" };
    }
    // Existing branch: no changes
    return {};
  },
});
