import React from 'react'
import { Box } from '@mui/material'


interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
  padding?: number | object;
}

export default function TabPanel({ 
  children, 
  value, 
  index, 
  padding = 0 
}: TabPanelProps) {
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`agent-tabpanel-${index}`}
      aria-labelledby={`agent-tab-${index}`}
    >
      {value === index && (
        <Box sx={{ p: padding }}>
          {children}
        </Box>
      )}
    </div>
  );
}


