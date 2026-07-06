import React from 'react'
import Article from '@mui/icons-material/Article'
import Code from '@mui/icons-material/Code'
import Description from '@mui/icons-material/Description'
import PictureAsPdf from '@mui/icons-material/PictureAsPdf'
import TableChart from '@mui/icons-material/TableChart'


/**
 * Format file size in bytes to human readable format
 * @param bytes - File size in bytes
 * @returns Formatted string (e.g., "1.5 MB")
 */
export const formatFileSize = (bytes: number): string => {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
};

/**
 * Format date string to human readable format
 * @param dateString - Date string (ISO format or Date object)
 * @returns Formatted date string
 */
export const formatDate = (dateString: string | Date): string => {
  if (!dateString) return 'N/A';
  
  try {
    const date = typeof dateString === 'string' ? new Date(dateString) : dateString;
    
    // Check if date is valid
    if (isNaN(date.getTime())) {
      return 'Invalid Date';
    }
    
    // Always show the actual date, not relative time
    const now = new Date();
    const diffInMs = now.getTime() - date.getTime();
    const diffInDays = diffInMs / (1000 * 60 * 60 * 24);
    
    if (diffInDays < 1) {
      // Today - show "Today"
      return 'Today';
    } else if (diffInDays < 7) {
      // This week - show day name
      return date.toLocaleDateString([], { weekday: 'short' });
    } else if (diffInDays < 365) {
      // This year - show month and day
      return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
    } else {
      // Older - show year
      return date.toLocaleDateString([], { year: 'numeric', month: 'short' });
    }
  } catch (error) {
    return 'Invalid Date';
  }
};

/**
 * Format time string from date
 * @param dateString - Date string (ISO format or Date object)
 * @returns Formatted time string
 */
export const formatTime = (dateString: string | Date): string => {
  if (!dateString) return 'N/A';
  
  try {
    const date = typeof dateString === 'string' ? new Date(dateString) : dateString;
    
    // Check if date is valid
    if (isNaN(date.getTime())) {
      return 'Invalid Date';
    }
    
    // Format as time only
    return date.toLocaleTimeString([], { 
      hour: '2-digit', 
      minute: '2-digit',
      hour12: true 
    });
  } catch (error) {
    return 'Invalid Date';
  }
};

/**
 * Get appropriate icon for file type
 * @param filename - Name of the file
 * @returns Material-UI icon component with appropriate color
 */
export const getFileIcon = (filename: string) => {
  const ext = filename.split('.').pop()?.toLowerCase();
  switch (ext) {
    case 'pdf': 
      return <PictureAsPdf color="error" />;
    case 'docx':
    case 'doc': 
      return <Description color="primary" />;
    case 'txt':
    case 'md': 
      return <Article color="info" />;
    case 'html':
    case 'htm': 
      return <Code color="warning" />;
    case 'json':
    case 'csv':
    case 'xml': 
      return <TableChart color="success" />;
    default: 
      return <Description />;
  }
};

/**
 * Get color for processing status
 * @param status - Processing status string
 * @returns Material-UI color string
 */
export const getStatusColor = (status: string): 'success' | 'warning' | 'error' | 'info' | 'default' => {
  const statusMap: Record<string, 'success' | 'warning' | 'error' | 'info' | 'default'> = {
    'completed': 'success',
    'processing': 'warning',
    'queued': 'info',
    'failed': 'error',
    'pending': 'warning',
    'active': 'success',
    'archived': 'warning',
    'deleted': 'error',
    'running': 'info',
    'default': 'default'
  };
  
  return statusMap[status] || 'default';
};

/**
 * Get color for approval status
 * @param status - Approval status string
 * @returns Material-UI color string
 */
export const getApprovalStatusColor = (status: string): 'success' | 'warning' | 'error' | 'default' => {
  const statusMap: Record<string, 'success' | 'warning' | 'error' | 'default'> = {
    'approved': 'success',
    'rejected': 'error',
    'pending': 'warning',
    'default': 'default'
  };
  
  return statusMap[status] || 'default';
};

/**
 * Get color for similarity score
 * @param score - Similarity score (0-1)
 * @returns Material-UI color string
 */
export const getSimilarityColor = (score: number): 'success' | 'primary' | 'warning' | 'error' => {
  if (score >= 0.9) return 'success';
  if (score >= 0.7) return 'primary';
  if (score >= 0.5) return 'warning';
  return 'error';
};

/**
 * Format similarity score as percentage
 * @param score - Similarity score (0-1)
 * @returns Formatted percentage string
 */
export const formatSimilarityScore = (score: number): string => {
  return `${(score * 100).toFixed(1)}%`;
}; 