// Package installtools provides tools for installation and state management
package installtools

// Tools are registered via init() functions in each file:
// - state.go: platform_state, platform_state_quick
// - profiles.go: profile_list, profile_create, profile_switch, profile_delete, profile_show
// - prerequisites.go: prerequisite_check, prerequisite_install, docker_daemon_start
