import React from 'react'
import { Avatar, Box, Paper } from '@mui/material'
import { keyframes } from '@mui/system'


interface TypingPlaceholderProps {
  agentName?: string;
}

const bounce = keyframes`
  0% { transform: translateY(0); opacity: .3; }
  20% { transform: translateY(-2px); opacity: .9; }
  40% { transform: translateY(0); opacity: .3; }
`;

export default function TypingPlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  const initial = (agentName || 'A').substring(0, 1);
  return (
    <Box sx={{ display: 'flex', justifyContent: 'flex-start', mb: 2 }}>
      <Avatar sx={{ width: 28, height: 28, mr: 1 }}>{initial}</Avatar>
      <Paper elevation={0} sx={{
        px: 1.5,
        py: 1,
        borderRadius: 2,
        bgcolor: 'background.paper',
        border: 1,
        borderColor: 'divider'
      }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, minWidth: 56, justifyContent: 'center' }}>
          {[0,1,2].map((i) => (
            <Box key={i} sx={{
              width: 6, height: 6, borderRadius: '50%',
              bgcolor: 'text.secondary', opacity: .6,
              animation: `${bounce} 1.2s ease-in-out ${i * 0.15}s infinite`
            }} />
          ))}
        </Box>
      </Paper>
    </Box>
  );
}






