import React, { useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import CloudOffIcon from '@mui/icons-material/CloudOff'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  AlertTitle,
  Box,
  Collapse,
  IconButton,
  Stack,
  Typography
} from '@mui/material'
import { DegradationHealth, DegradedEntity, ProviderIssue, useDegradationStatus } from '../../hooks/useDegradationStatus'
import { GameChip, GameLearnMoreLink } from '../game'
import { ABOUT_PROJECT_URL } from '../../constants/aboutProject'
/**
 * Degradation Banner Component
 *
 * Displays warnings when the platform, ecosystems, or agents are experiencing
 * degradation or are disabled. Part of Phase 5 (UI Integration) of the
 * self-healing system.
 *
 * Usage:
 *   <DegradationBanner />  // Auto-fetches status
 *   <DegradationBanner health={healthData} />  // Use provided data
 */

interface DegradationBannerProps {
  /** Pre-fetched health data (optional - will auto-fetch if not provided) */
  health?: DegradationHealth | null;
  /** Whether banner can be dismissed */
  dismissible?: boolean;
  /** Show details section (affected entities) */
  showDetails?: boolean;
  /** Scope filter: only show issues for specific scope */
  scope?: "platform" | "ecosystem" | "agent" | "all";
  /** Ecosystem ID filter (for ecosystem-specific pages) */
  ecosystemId?: number;
  /** Agent ID filter (for agent-specific pages) */
  agentId?: number;
}

function getSeverity(
  status: "healthy" | "degraded" | "disabled"
): "success" | "warning" | "error" {
  switch (status) {
    case "disabled":
      return "error";
    case "degraded":
      return "warning";
    default:
      return "success";
  }
}

function getIcon(status: "healthy" | "degraded" | "disabled") {
  switch (status) {
    case "disabled":
      return <ErrorIcon />;
    case "degraded":
      return <WarningIcon />;
    default:
      return null;
  }
}

function formatProviderIssue(issue: ProviderIssue): string {
  const parts = [issue.provider];
  if (issue.model) {
    parts.push(`(${issue.model})`);
  }
  parts.push(`- ${issue.state === "open" ? "unavailable" : "recovering"}`);
  if (issue.last_error_type) {
    parts.push(`(${issue.last_error_type})`);
  }
  return parts.join(" ");
}

export const DegradationBanner: React.FC<DegradationBannerProps> = ({
  health: providedHealth,
  dismissible = true,
  showDetails = true,
  scope = "all",
  ecosystemId,
  agentId,
}) => {
  const [dismissed, setDismissed] = useState(false);
  const [expanded, setExpanded] = useState(false);

  // Use provided health or fetch from API
  const { health: fetchedHealth, hasIssues: fetchedHasIssues } =
    useDegradationStatus({ refetchInterval: dismissed ? 0 : 30000 });

  const health = providedHealth ?? fetchedHealth;

  if (!health || !health.has_issues || dismissed) {
    return null;
  }

  // Filter based on scope and IDs
  let relevantIssues = {
    platform: health.platform !== "healthy",
    ecosystems: health.degraded_ecosystems,
    agents: health.degraded_agents,
    providers: health.provider_issues,
  };

  if (scope === "ecosystem" && ecosystemId) {
    relevantIssues.ecosystems = relevantIssues.ecosystems.filter(
      (e) => e.id === ecosystemId
    );
    relevantIssues.agents = []; // Don't show agent issues on ecosystem-scoped banner
    relevantIssues.platform = false;
  } else if (scope === "agent" && agentId) {
    relevantIssues.agents = relevantIssues.agents.filter(
      (a) => a.id === agentId
    );
    relevantIssues.ecosystems = [];
    relevantIssues.platform = false;
  }

  const hasRelevantIssues =
    relevantIssues.platform ||
    relevantIssues.ecosystems.length > 0 ||
    relevantIssues.agents.length > 0 ||
    relevantIssues.providers.length > 0;

  if (!hasRelevantIssues) {
    return null;
  }

  // Determine overall severity
  let severity: "warning" | "error" = "warning";
  if (
    health.platform === "disabled" ||
    relevantIssues.ecosystems.some((e) => e.status === "disabled") ||
    relevantIssues.agents.some((a) => a.status === "disabled")
  ) {
    severity = "error";
  }

  // Build title and message
  let title = "Performance Issues Detected";
  let message = "Some services may be temporarily affected.";

  if (health.platform === "disabled") {
    title = "Platform Maintenance";
    message =
      "The platform is currently undergoing maintenance. Some features may be unavailable.";
  } else if (health.platform === "degraded") {
    title = "Platform Performance Issues";
    message =
      "The platform is experiencing performance issues. Response times may be slower than usual.";
  } else if (relevantIssues.providers.length > 0) {
    title = "AI Provider Issues";
    message =
      "One or more AI providers are experiencing issues. Some agents may be slower or temporarily unavailable.";
  } else if (relevantIssues.ecosystems.length > 0) {
    title = "Ecosystem Issues";
    message = `${relevantIssues.ecosystems.length} ecosystem(s) are experiencing issues.`;
  } else if (relevantIssues.agents.length > 0) {
    title = "Agent Issues";
    message = `${relevantIssues.agents.length} agent(s) are experiencing issues.`;
  }

  const hasDetails =
    showDetails &&
    (relevantIssues.ecosystems.length > 0 ||
      relevantIssues.agents.length > 0 ||
      relevantIssues.providers.length > 0);

  return (
    <Alert
      severity={severity}
      icon={severity === "error" ? <CloudOffIcon /> : <WarningIcon />}
      sx={{ mb: 2 }}
      action={
        <Stack direction="row" spacing={0.5}>
          {hasDetails && (
            <IconButton
              aria-label={expanded ? "hide details" : "show details"}
              color="inherit"
              size="small"
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </IconButton>
          )}
          {dismissible && (
            <IconButton
              aria-label="dismiss"
              color="inherit"
              size="small"
              onClick={() => setDismissed(true)}
            >
              <CloseIcon fontSize="inherit" />
            </IconButton>
          )}
        </Stack>
      }
    >
      <AlertTitle>{title}</AlertTitle>
      <Typography variant="body2">
        {message}{' '}
        <GameLearnMoreLink to={ABOUT_PROJECT_URL} agentAction="about-project">
          Learn more
        </GameLearnMoreLink>
      </Typography>

      {hasDetails && (
        <Collapse in={expanded}>
          <Box sx={{ mt: 1.5, pt: 1.5, borderTop: 1, borderColor: "divider" }}>
            {relevantIssues.providers.length > 0 && (
              <Box sx={{ mb: 1 }}>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  display="block"
                  gutterBottom
                >
                  Provider Issues:
                </Typography>
                <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
                  {relevantIssues.providers.map((issue, idx) => (
                    <GameChip
                      key={`provider-${idx}`}
                      label={formatProviderIssue(issue)}
                      size="small"
                      color={issue.state === "open" ? "error" : "warning"}
                      variant="outlined"
                    />
                  ))}
                </Stack>
              </Box>
            )}

            {relevantIssues.ecosystems.length > 0 && (
              <Box sx={{ mb: 1 }}>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  display="block"
                  gutterBottom
                >
                  Affected Ecosystems:
                </Typography>
                <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
                  {relevantIssues.ecosystems.map((eco) => (
                    <GameChip
                      key={`eco-${eco.id}`}
                      label={`#${eco.id}: ${eco.reason || eco.status}`}
                      size="small"
                      color={eco.status === "disabled" ? "error" : "warning"}
                      variant="outlined"
                    />
                  ))}
                </Stack>
              </Box>
            )}

            {relevantIssues.agents.length > 0 && (
              <Box>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  display="block"
                  gutterBottom
                >
                  Affected Agents:
                </Typography>
                <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
                  {relevantIssues.agents.map((agent) => (
                    <GameChip
                      key={`agent-${agent.id}`}
                      label={`#${agent.id}: ${agent.reason || agent.status}`}
                      size="small"
                      color={agent.status === "disabled" ? "error" : "warning"}
                      variant="outlined"
                    />
                  ))}
                </Stack>
              </Box>
            )}
          </Box>
        </Collapse>
      )}
    </Alert>
  );
};

export default DegradationBanner;
