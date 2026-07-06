package tools

// This file documents the tool package architecture.
//
// Tools are organized into category packages (docker, database, lifecycle, etc.)
// and auto-register themselves via init() functions when imported.
//
// To use all tools, import them in your application entry point:
//
//   import (
//       _ "github.com/laborforge/cli/internal/tools/catalogtools"
//       _ "github.com/laborforge/cli/internal/tools/database"
//       _ "github.com/laborforge/cli/internal/tools/docker"
//       _ "github.com/laborforge/cli/internal/tools/healthtools"
//       _ "github.com/laborforge/cli/internal/tools/lifecycle"
//       _ "github.com/laborforge/cli/internal/tools/passwordgate"
//       _ "github.com/laborforge/cli/internal/tools/system"
//       _ "github.com/laborforge/cli/internal/tools/testtools"
//   )
//
// Then use tools.Global() to access the registry.
//
// To add a new tool category:
// 1. Create a new package under internal/tools/
// 2. Implement tools with the Tool interface
// 3. Create an init.go that calls tools.Register() for each tool
// 4. Add a blank import to your application entry point
