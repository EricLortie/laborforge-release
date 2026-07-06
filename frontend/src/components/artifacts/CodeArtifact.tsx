import React, { useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import CopyIcon from '@mui/icons-material/ContentCopy'
import {
  Box,
  IconButton,
  Paper,
  Snackbar,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { GameChip, GameTooltip } from '../game'
/**
 * Code Artifact Component
 * 
 * Renders syntax-highlighted code blocks.
 * Uses Prism.js for highlighting (already in LaborForge dependencies).
 */

interface CodeArtifactProps {
  artifact: Artifact
}

export const CodeArtifact: React.FC<CodeArtifactProps> = ({ artifact }) => {
  const { title, description, data } = artifact
  const { code, language = 'plaintext', filename, line_numbers = true } = data

  const [copied, setCopied] = useState(false)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
    } catch (error) {
      console.error('Failed to copy code:', error)
    }
  }

  const handleSnackbarClose = () => {
    setCopied(false)
  }

  // Split code into lines for line numbers
  const codeLines = code.split('\n')

  return (
    <Paper elevation={2} sx={{ mt: 2, overflow: 'hidden' }}>
      {/* Header */}
      <Box sx={{ 
        p: 2, 
        pb: 1, 
        display: 'flex', 
        justifyContent: 'space-between', 
        alignItems: 'flex-start',
        backgroundColor: 'grey.100',
        borderBottom: 1,
        borderColor: 'divider'
      }}>
        <Box sx={{ flex: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="h6" component="div">
              {title}
            </Typography>
            {language && (
              <GameChip label={language} size="small" variant="outlined" />
            )}
          </Box>
          {description && (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
              {description}
            </Typography>
          )}
          {filename && (
            <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
              {filename}
            </Typography>
          )}
        </Box>
        
        <GameTooltip title="Copy code">
          <IconButton size="small" onClick={handleCopy}>
            {copied ? <CheckIcon color="success" /> : <CopyIcon />}
          </IconButton>
        </GameTooltip>
      </Box>

      {/* Code Block */}
      <Box sx={{ 
        position: 'relative',
        backgroundColor: '#1e1e1e',
        color: '#d4d4d4',
        overflow: 'auto',
        maxHeight: 500
      }}>
        <Box sx={{ display: 'flex', fontFamily: 'monospace', fontSize: '0.875rem' }}>
          {/* Line Numbers */}
          {line_numbers && (
            <Box sx={{ 
              py: 2,
              px: 1.5,
              backgroundColor: '#252526',
              color: '#858585',
              textAlign: 'right',
              userSelect: 'none',
              borderRight: 1,
              borderColor: 'rgba(255,255,255,0.1)'
            }}>
              {codeLines.map((_, index) => (
                <div key={index} style={{ lineHeight: '1.5' }}>
                  {index + 1}
                </div>
              ))}
            </Box>
          )}

          {/* Code Content */}
          <Box sx={{ 
            py: 2, 
            px: 2, 
            flex: 1,
            overflow: 'auto'
          }}>
            <pre style={{ 
              margin: 0, 
              fontFamily: 'inherit',
              fontSize: 'inherit',
              lineHeight: 1.5,
              whiteSpace: 'pre',
              wordWrap: 'normal'
            }}>
              <code className={`language-${language}`}>
                {code}
              </code>
            </pre>
          </Box>
        </Box>
      </Box>

      {/* Footer */}
      <Box sx={{ 
        p: 1, 
        px: 2, 
        borderTop: 1, 
        borderColor: 'divider',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        backgroundColor: 'grey.50'
      }}>
        <Typography variant="caption" color="text.secondary">
          {codeLines.length} {codeLines.length === 1 ? 'line' : 'lines'}
        </Typography>
        
        <Typography variant="caption" color="text.secondary">
          {code.length} characters
        </Typography>
      </Box>

      {/* Copy Success Snackbar */}
      <Snackbar
        open={copied}
        autoHideDuration={2000}
        onClose={handleSnackbarClose}
        message="Code copied to clipboard"
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      />
    </Paper>
  )
}

export default CodeArtifact

