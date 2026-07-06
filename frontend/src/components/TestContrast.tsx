import React from 'react'
import { Box, Paper, Typography } from '@mui/material'
// Test component to verify contrast fixes are working


const TestContrast: React.FC = () => {
  return (
    <Box sx={{ p: 4, display: 'flex', flexDirection: 'column', gap: 2 }}>
      <Typography variant="h4" gutterBottom>
        Contrast Test Components
      </Typography>

      {/* Test Paper with default background (should be white in light mode) */}
      <Paper sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Default Paper Component
        </Typography>
        <Typography variant="body1">
          This text should be clearly visible with dark color on the light background.
        </Typography>
      </Paper>

      {/* Test Paper with explicit white background */}
      <Paper sx={{ p: 3, bgcolor: 'white' }}>
        <Typography variant="h6" gutterBottom>
          Explicit White Background Paper
        </Typography>
        <Typography variant="body1">
          This text should definitely be dark on white background.
        </Typography>
      </Paper>

      {/* Test Paper with light gray background */}
      <Paper sx={{ p: 3, bgcolor: '#f5f5f5' }}>
        <Typography variant="h6" gutterBottom>
          Light Gray Background Paper
        </Typography>
        <Typography variant="body1">
          This text should be dark on light gray background.
        </Typography>
      </Paper>

      {/* Test Paper with very light background */}
      <Paper sx={{ p: 3, bgcolor: '#fafafa' }}>
        <Typography variant="h6" gutterBottom>
          Very Light Background Paper
        </Typography>
        <Typography variant="body1">
          This text should be dark on very light background.
        </Typography>
      </Paper>

      {/* Test nested elements */}
      <Paper sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Nested Typography Elements
        </Typography>
        <Box sx={{ bgcolor: 'white', p: 2, mb: 2 }}>
          <Typography variant="body2">
            This nested box with white background should have dark text.
          </Typography>
        </Box>
        <Typography variant="body1">
          This is regular text in the paper.
        </Typography>
      </Paper>

      {/* Test primary colored background (should have white text) */}
      <Paper sx={{ p: 3, bgcolor: 'primary.main' }}>
        <Typography variant="h6" gutterBottom sx={{ color: 'primary.contrastText' }}>
          Primary Color Background
        </Typography>
        <Typography variant="body1" sx={{ color: 'primary.contrastText' }}>
          This text should be white on the primary colored background.
        </Typography>
      </Paper>
    </Box>
  );
};

export default TestContrast;
