package main

import (
	"embed"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/menu"
	"github.com/wailsapp/wails/v2/pkg/menu/keys"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	wruntime "github.com/wailsapp/wails/v2/pkg/runtime"
)

//go:embed all:frontend/dist
var assets embed.FS

// desktopBuild identifies the Console binary ITSELF (axis 3) — not the platform
// code/stack it opens. Set at build time via ldflags, e.g.:
//
//	wails build -ldflags "-X main.desktopBuild=$(git rev-parse --short HEAD)"
//
// Defaults to "dev" for an unstamped local build. Reported by App.Version() so
// the UI / auto-updater can tell whether the running exe is behind the source —
// distinct from whether the docker stack is behind (which UpdateStack rebuilds).
var desktopBuild = "dev"

// main boots the LaborForge desktop shell: a native window whose setup screen
// drives detect → install Docker → bring up the stack, then navigates the
// embedded webview to the running frontend. All logic lives in the bound App
// (see app.go) / internal/appservice.
func main() {
	setAppUserModelID() // stable taskbar identity (see appid_windows.go)
	app := NewApp()

	// Native menu so the shell is always reachable after navigating to the site
	// (WindowReloadApp reloads the embedded shell, not the navigated URL).
	appMenu := menu.NewMenu()
	lf := appMenu.AddSubmenu("LaborForge Console")
	lf.AddText("Console", keys.Combo("h", keys.CmdOrCtrlKey, keys.ShiftKey), func(_ *menu.CallbackData) {
		wruntime.WindowReloadApp(app.ctx)
	})
	// Browser-style history navigation for the navigated site. Uses the
	// webview's own history (WebView2 ExecuteScript), so it also works to back
	// out of a cross-origin dead-end like a Google OAuth error page. "Console"
	// above is the full escape hatch back to the embedded shell.
	lf.AddText("Back", keys.CmdOrCtrl("["), func(_ *menu.CallbackData) {
		wruntime.WindowExecJS(app.ctx, "window.history.back()")
	})
	lf.AddText("Forward", keys.CmdOrCtrl("]"), func(_ *menu.CallbackData) {
		wruntime.WindowExecJS(app.ctx, "window.history.forward()")
	})
	lf.AddText("Reload", keys.CmdOrCtrl("r"), func(_ *menu.CallbackData) {
		wruntime.WindowReload(app.ctx)
	})
	lf.AddSeparator()
	lf.AddText("Quit", keys.CmdOrCtrl("q"), func(_ *menu.CallbackData) {
		wruntime.Quit(app.ctx)
	})
	help := appMenu.AddSubmenu("Help")
	help.AddText("About LaborForge Console", nil, func(_ *menu.CallbackData) {
		_, _ = wruntime.MessageDialog(app.ctx, wruntime.MessageDialogOptions{
			Type:    wruntime.InfoDialog,
			Title:   "LaborForge Console",
			Message: "LaborForge Console\n\nThe operator console for your LaborForge platform — install Docker, run and audit the stack, and open the live site.",
		})
	})

	err := wails.Run(&options.App{
		Title: "LaborForge Console",
		Menu:  appMenu,
		// Single-instance: a second launch focuses the existing window.
		SingleInstanceLock: &options.SingleInstanceLock{
			UniqueId: "laborforge-desktop",
			OnSecondInstanceLaunch: func(_ options.SecondInstanceData) {
				wruntime.WindowUnminimise(app.ctx)
				wruntime.WindowShow(app.ctx)
			},
		},
		Width:     1280, // restore size when un-maximized (clearly rectangular)
		Height:    820,
		MinWidth:  900,
		MinHeight: 600,
		// Start expanded — the shell is a control surface, not a dialog.
		WindowStartState: options.Maximised,
		AssetServer: &assetserver.Options{
			Assets: assets,
		},
		OnStartup: app.startup,
		Bind:      []interface{}{app},
	})
	if err != nil {
		println("LaborForge desktop failed to start:", err.Error())
	}
}
