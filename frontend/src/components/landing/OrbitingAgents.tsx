import React, { useMemo } from 'react'
import HubIcon from '@mui/icons-material/Psychology'
import { Box, Typography, alpha, keyframes, useMediaQuery } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { keyboardClickable } from '../../utils/a11y'
import LandingVoiceChatBubble from './LandingVoiceChatBubble'
import LandingAgentLinkBubble from './LandingAgentLinkBubble'
/**
 * OrbitingAgents Component
 *
 * Agent bubbles arranged around a central "Discover" hub. Each bubble offers
 * voice chat when voice is available (see `voiceAvailable`) and otherwise links
 * to the agent's public text chat. Bubbles settle in with a gentle fade and
 * then hold still; the hub keeps a calm pulse so the constellation reads as
 * alive without the jitter of per-bubble motion. Honors prefers-reduced-motion.
 */



export interface OrbitingAgent {
  id: number;
  slug?: string;
  name: string;
  ecosystemId: number;
  ecosystemSlug: string;
  ecosystemName: string;
  avatarUrl?: string;
  ecosystemLogoUrl?: string;
}

export interface OrbitingAgentsProps {
  agents: OrbitingAgent[];
  size?: number;  // Container size
  orbitRadius?: number;  // Distance from center to agents
  /** When false (default), bubbles link to text chat instead of starting voice. */
  voiceAvailable?: boolean;
  onAgentConversationCreated?: (agentId: number, conversationId: number) => void;
}

// Gentle settle-in: a soft fade and slight scale-up, no spin or overshoot, so
// bubbles arrive calmly instead of swirling into place.
const riseIn = keyframes`
  from { transform: translate(-50%, -50%) scale(0.94); opacity: 0; }
  to   { transform: translate(-50%, -50%) scale(1); opacity: 1; }
`;

// Calm pulse for the central hub — the one bit of sustained motion, slow and
// subtle so the constellation feels alive without wobbling.
const hubPulse = keyframes`
  0%, 100% { transform: translate(-50%, -50%) scale(1); box-shadow: 0 0 36px rgba(99, 102, 241, 0.32); }
  50% { transform: translate(-50%, -50%) scale(1.015); box-shadow: 0 0 48px rgba(99, 102, 241, 0.45); }
`;

// Faint, synchronized shimmer on the connection lines.
const linePulse = keyframes`
  0%, 100% { opacity: 0.28; }
  50% { opacity: 0.42; }
`;

export default function OrbitingAgents({
  agents,
  size = 500,
  orbitRadius = 180,
  voiceAvailable = false,
  onAgentConversationCreated
}: OrbitingAgentsProps) {
  const navigate = useNavigate();
  const reduceMotion = useMediaQuery('(prefers-reduced-motion: reduce)');

  // Calculate positions for up to 5 agents around the orbit
  const agentPositions = useMemo(() => {
    const count = Math.min(agents.length, 5);
    const positions: Array<{ x: number; y: number; angle: number }> = [];
    
    // Start from top and distribute evenly
    const startAngle = -90;  // Start from top
    const angleStep = 360 / count;
    
    for (let i = 0; i < count; i++) {
      const angle = startAngle + (i * angleStep);
      const rad = (angle * Math.PI) / 180;
      positions.push({
        x: Math.cos(rad) * orbitRadius,
        y: Math.sin(rad) * orbitRadius,
        angle
      });
    }
    
    return positions;
  }, [agents.length, orbitRadius]);

  const centerX = size / 2;
  const centerY = size / 2;
  const hubSize = 120;
  const bubbleSize = 70;

  return (
    <Box
      sx={{
        position: 'relative',
        width: size,
        height: size,
        margin: '0 auto'
      }}
    >
      {/* Connection lines (SVG) */}
      <svg
        style={{
          position: 'absolute',
          inset: 0,
          width: '100%',
          height: '100%',
          pointerEvents: 'none'
        }}
      >
        <defs>
          <linearGradient id="lineGradient" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor={alpha('#6366f1', 0.1)} />
            <stop offset="50%" stopColor={alpha('#6366f1', 0.4)} />
            <stop offset="100%" stopColor={alpha('#6366f1', 0.1)} />
          </linearGradient>
        </defs>
        
        {agentPositions.map((pos, i) => (
          <line
            key={`line-${i}`}
            x1={centerX}
            y1={centerY}
            x2={centerX + pos.x}
            y2={centerY + pos.y}
            stroke="url(#lineGradient)"
            strokeWidth="1"
            strokeDasharray="4 4"
            style={{
              opacity: reduceMotion ? 0.35 : undefined,
              animation: reduceMotion ? 'none' : `${linePulse} 4s ease-in-out infinite`
            }}
          />
        ))}
      </svg>

      {/* Central Hub */}
      <Box
        onClick={() => navigateWithIntent(navigate, '/discover')}
        {...keyboardClickable(() => navigateWithIntent(navigate, '/discover'))}
        aria-label="Discover ecosystems"
        sx={{
          position: 'absolute',
          left: centerX,
          top: centerY,
          transform: 'translate(-50%, -50%)',
          width: hubSize,
          height: hubSize,
          borderRadius: '50%',
          background: `linear-gradient(135deg, ${alpha('#6366f1', 0.3)} 0%, ${alpha('#ec4899', 0.3)} 100%)`,
          border: '2px solid',
          borderColor: alpha('#6366f1', 0.5),
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          cursor: 'pointer',
          animation: reduceMotion ? 'none' : `${hubPulse} 4s ease-in-out infinite`,
          zIndex: 2,
          transition: 'all 0.3s ease',
          '&:hover': {
            borderColor: '#6366f1',
            '& .hub-icon': {
              transform: 'scale(1.1)'
            }
          }
        }}
      >
        <HubIcon 
          className="hub-icon"
          sx={{ 
            fontSize: 50, 
            color: '#a5b4fc',
            transition: 'transform 0.3s ease'
          }} 
        />
        <Typography
          variant="caption"
          sx={{
            color: alpha('#fff', 0.7),
            fontSize: 10,
            mt: 0.5
          }}
        >
          Discover
        </Typography>
      </Box>

      {/* Orbiting Agent Bubbles */}
      {agents.slice(0, 4).map((agent, index) => {
        const pos = agentPositions[index];
        if (!pos) return null;

        const settleDelay = index * 0.08;  // Subtle cohesive entrance, not a cascade

        return (
          <Box
            key={agent.id}
            sx={{
              position: 'absolute',
              left: centerX + pos.x,
              top: centerY + pos.y,
              transform: 'translate(-50%, -50%)',
              animation: reduceMotion ? 'none' : `${riseIn} 0.45s ease-out ${settleDelay}s both`,
              opacity: reduceMotion ? 1 : 0,  // 'both' fill drives opacity while animating
              zIndex: 1
            }}
          >
            {voiceAvailable ? (
              <LandingVoiceChatBubble
                agentId={agent.id}
                ecosystemId={agent.ecosystemId}
                agentName={agent.name}
                ecosystemName={agent.ecosystemName}
                agentAvatar={agent.avatarUrl}
                ecosystemLogo={agent.ecosystemLogoUrl}
                ecosystemSlug={agent.ecosystemSlug}
                size="md"
                context={{
                  source: 'landing_page',
                  source_url: '/',
                  source_component: 'orbiting_agents',
                  source_description: `Voice chat initiated from the landing page orbiting agents feature with ${agent.ecosystemName}`,
                  origin: 'user_initiated',
                  extra: {
                    guest_visibility: 'public',
                  },
                }}
              />
            ) : (
              <LandingAgentLinkBubble
                agentName={agent.name}
                agentSlug={agent.slug}
                agentAvatar={agent.avatarUrl}
                ecosystemLogo={agent.ecosystemLogoUrl}
                ecosystemName={agent.ecosystemName}
                size="md"
              />
            )}
          </Box>
        );
      })}

      {/* Labels are now displayed by ChatBubble component */}
    </Box>
  );
}

