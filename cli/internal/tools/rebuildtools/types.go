// Package rebuildtools provides smart rebuild detection for the LaborForge CLI.
package rebuildtools

import "fmt"

// DeploymentPlan represents what services need to be built/restarted
type DeploymentPlan struct {
	ServicesToBuild   []string `json:"services_to_build"`
	ServicesToRestart []string `json:"services_to_restart"`
	ServicesUnchanged []string `json:"services_unchanged"`
	FromCommit        string   `json:"from_commit,omitempty"`
	ToCommit          string   `json:"to_commit,omitempty"`
	ChangedFiles      []string `json:"changed_files,omitempty"`
	Reason            string   `json:"reason"`
}

// GetServicesToBuild returns the list of services that need building
func (p *DeploymentPlan) GetServicesToBuild() []string {
	return p.ServicesToBuild
}

// GetServicesToRestart returns the list of services that need restarting
func (p *DeploymentPlan) GetServicesToRestart() []string {
	return p.ServicesToRestart
}

// DeploymentState tracks persistent deployment information
type DeploymentState struct {
	LastDeployedCommit string            `json:"last_deployed_commit,omitempty"`
	LastDeployTime     string            `json:"last_deploy_time,omitempty"`
	ServiceVersions    map[string]string `json:"service_versions,omitempty"`
}

// DeploymentResult holds the result of executing a deployment
type DeploymentResult struct {
	Success           bool            `json:"success"`
	Plan              *DeploymentPlan `json:"plan"`
	ServicesBuilt     []string        `json:"services_built"`
	ServicesRestarted []string        `json:"services_restarted"`
	ServicesFailed    []string        `json:"services_failed"`
	DurationSeconds   float64         `json:"duration_seconds"`
	Error             string          `json:"error,omitempty"`
	Logs              []string        `json:"logs,omitempty"`
}

func formatFilesChanged(count int) string {
	if count == 1 {
		return "1 file changed"
	}
	return fmt.Sprintf("%d files changed", count)
}
