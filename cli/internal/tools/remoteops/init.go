package remoteops

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register remote ops tools
	tools.Register(&RemoteStatusTool{})
	tools.Register(&RemoteAnalyticsTool{})
	tools.Register(&RemoteDiagnosticsTool{})
	tools.Register(&RemoteErrorSummaryTool{})
	tools.Register(&RemoteTaskStatusTool{})
	tools.Register(&RemoteModelSyncTool{})
	tools.Register(&RemoteConversationsTool{})
	tools.Register(&RemoteMCPTool{})
	tools.Register(&RemoteHealthProbeTool{})
}
