import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Box, Typography, alpha, useTheme } from '@mui/material'
import { useViewport } from 'reactflow'
import { TimePositionMapping } from './TimelineCanvas'
/**
 * Time Axis Component
 * 
 * A fixed bottom element that displays a dynamic time scale
 * synchronized with the timeline viewport using the exact same
 * coordinate system as the node layout.
 */



export interface TimeAxisProps {
  /** Earliest timestamp in the timeline */
  startTime: Date | null;
  /** Latest timestamp in the timeline */
  endTime: Date | null;
  /** Pixels per hour used in layout calculation */
  pixelsPerHour: number;
  /** Minimum spacing between nodes */
  minSpacing: number;
  /** Time-to-position mapping from layout calculation */
  timeMapping: TimePositionMapping;

  /** Optional large-gap indicator (helps explain "time jump" affordances) */
  gapIndicator?: {
    fromMs: number;
    toMs: number;
    label: string;
  };
}

/**
 * Format time for display on axis
 */
const formatTimeLabel = (date: Date, showDate: boolean, showSeconds: boolean = false): string => {
  if (showDate) {
    return date.toLocaleString([], { 
      month: 'short', 
      day: 'numeric',
      hour: '2-digit', 
      minute: '2-digit' 
    });
  }
  if (showSeconds) {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
};

/**
 * Interpolate x position for a given timestamp using the time mapping
 * This handles the hybrid time/min-spacing algorithm correctly
 */
const interpolateXPosition = (
  timestampMs: number,
  timeMapping: TimePositionMapping
): number => {
  const { timeToX, startTimeMs, endTimeMs, totalXRange } = timeMapping;
  
  // Get sorted time slots
  const timeSlots = Array.from(timeToX.keys()).sort((a, b) => a - b);
  
  if (timeSlots.length === 0) return 0;
  if (timeSlots.length === 1) return timeToX.get(timeSlots[0]) || 0;
  
  // If before first slot, extrapolate
  if (timestampMs <= timeSlots[0]) {
    return timeToX.get(timeSlots[0]) || 0;
  }
  
  // If after last slot, extrapolate
  if (timestampMs >= timeSlots[timeSlots.length - 1]) {
    return timeToX.get(timeSlots[timeSlots.length - 1]) || totalXRange;
  }
  
  // Find the two slots this timestamp falls between
  for (let i = 0; i < timeSlots.length - 1; i++) {
    const slot1 = timeSlots[i];
    const slot2 = timeSlots[i + 1];
    
    if (timestampMs >= slot1 && timestampMs <= slot2) {
      const x1 = timeToX.get(slot1) || 0;
      const x2 = timeToX.get(slot2) || 0;
      
      // Linear interpolation between the two known positions
      const timeFraction = (timestampMs - slot1) / (slot2 - slot1);
      return x1 + timeFraction * (x2 - x1);
    }
  }
  
  return 0;
};

export const TimeAxis: React.FC<TimeAxisProps> = ({
  startTime,
  endTime,
  pixelsPerHour,
  minSpacing,
  timeMapping,
  gapIndicator,
}) => {
  const theme = useTheme();
  const viewport = useViewport();
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(0);
  
  // Track container width
  useEffect(() => {
    const updateWidth = () => {
      if (containerRef.current) {
        setContainerWidth(containerRef.current.offsetWidth);
      }
    };
    updateWidth();
    window.addEventListener('resize', updateWidth);
    return () => window.removeEventListener('resize', updateWidth);
  }, []);
  
  /**
   * Calculate visible time range based on viewport position
   * Returns timestamps for left and right edges of visible area
   */
  const visibleTimeRange = useMemo(() => {
    if (!startTime || !endTime || !timeMapping || containerWidth === 0) {
      return { leftTime: null, rightTime: null };
    }
    
    const { x: viewX, zoom } = viewport;
    const { timeToX, startTimeMs, endTimeMs } = timeMapping;
    
    // Calculate visible x range in node coordinate space
    const visibleLeftX = -viewX / zoom;
    const visibleRightX = (containerWidth - viewX) / zoom;
    
    // Get sorted time slots for reverse lookup
    const timeSlots = Array.from(timeToX.entries()).sort((a, b) => a[1] - b[1]); // Sort by x position
    
    // Interpolate timestamp from x position
    const xToTime = (targetX: number): Date | null => {
      if (timeSlots.length === 0) return null;
      if (timeSlots.length === 1) return new Date(timeSlots[0][0]);
      
      // Find the two positions this x falls between
      for (let i = 0; i < timeSlots.length - 1; i++) {
        const [time1, x1] = timeSlots[i];
        const [time2, x2] = timeSlots[i + 1];
        
        if (targetX >= x1 && targetX <= x2) {
          const xFraction = (targetX - x1) / (x2 - x1);
          const interpolatedMs = time1 + xFraction * (time2 - time1);
          return new Date(interpolatedMs);
        }
      }
      
      // Extrapolate if outside range
      if (targetX < timeSlots[0][1]) {
        return new Date(startTimeMs);
      }
      if (targetX > timeSlots[timeSlots.length - 1][1]) {
        return new Date(endTimeMs);
      }
      
      return null;
    };
    
    return {
      leftTime: xToTime(visibleLeftX),
      rightTime: xToTime(visibleRightX),
    };
  }, [startTime, endTime, timeMapping, viewport, containerWidth]);
  
  // Generate time markers that align with the layout coordinate system
  const timeMarkers = useMemo(() => {
    if (!startTime || !endTime || !timeMapping) return [];
    
    const { x: viewX, zoom } = viewport;
    const startMs = startTime.getTime();
    const endMs = endTime.getTime();
    const totalDurationMs = endMs - startMs;
    
    if (totalDurationMs <= 0) return [];
    
    // Calculate visible x range in node coordinate space
    const visibleLeftX = -viewX / zoom;
    const visibleRightX = (containerWidth - viewX) / zoom;
    
    // Determine appropriate time step based on duration and zoom
    const visibleDurationEstimate = totalDurationMs * (containerWidth / (timeMapping.totalXRange * zoom || 1));
    
    let stepMs: number;
    const SECOND = 1000;
    const MINUTE = 60 * SECOND;
    const HOUR = 60 * MINUTE;
    const DAY = 24 * HOUR;
    
    // Choose step size for denser markers (aim for 10-20 visible marks)
    // Use smaller steps for more granular time indication
    if (visibleDurationEstimate < 2 * MINUTE) {
      stepMs = 10 * SECOND; // Every 10 seconds
    } else if (visibleDurationEstimate < 5 * MINUTE) {
      stepMs = 30 * SECOND; // Every 30 seconds
    } else if (visibleDurationEstimate < 15 * MINUTE) {
      stepMs = MINUTE; // Every minute
    } else if (visibleDurationEstimate < 30 * MINUTE) {
      stepMs = 2 * MINUTE; // Every 2 minutes
    } else if (visibleDurationEstimate < HOUR) {
      stepMs = 5 * MINUTE; // Every 5 minutes
    } else if (visibleDurationEstimate < 2 * HOUR) {
      stepMs = 10 * MINUTE; // Every 10 minutes
    } else if (visibleDurationEstimate < 6 * HOUR) {
      stepMs = 15 * MINUTE; // Every 15 minutes
    } else if (visibleDurationEstimate < 12 * HOUR) {
      stepMs = 30 * MINUTE; // Every 30 minutes
    } else if (visibleDurationEstimate < 24 * HOUR) {
      stepMs = HOUR; // Every hour
    } else if (visibleDurationEstimate < 3 * DAY) {
      stepMs = 3 * HOUR; // Every 3 hours
    } else if (visibleDurationEstimate < 7 * DAY) {
      stepMs = 6 * HOUR; // Every 6 hours
    } else {
      stepMs = 12 * HOUR; // Every 12 hours
    }
    
    // Round start time down to nearest step
    const firstMarkerMs = Math.floor(startMs / stepMs) * stepMs;
    
    // Track if we should show seconds (for sub-minute steps)
    const showSeconds = stepMs < MINUTE;
    const showAllLabels = zoom >= 0.9 && stepMs <= 15 * MINUTE;
    
    const markers: { time: Date; screenX: number; nodeX: number; isMinor: boolean; showSeconds: boolean; showLabel: boolean }[] = [];
    
    // Allow more markers for denser display
    for (let ms = firstMarkerMs; ms <= endMs + stepMs && markers.length < 120; ms += stepMs) {
      // Calculate x position using the same algorithm as the layout
      const nodeX = interpolateXPosition(ms, timeMapping);
      
      // Convert to screen coordinates
      const screenX = nodeX * zoom + viewX;
      
      // Determine if this is a minor tick (every other one)
      const tickIndex = Math.round((ms - firstMarkerMs) / stepMs);
      const isMinor = tickIndex % 2 !== 0;
      
      // Only include if within visible area (with buffer)
      if (screenX >= -100 && screenX <= containerWidth + 100) {
        markers.push({
          time: new Date(ms),
          screenX,
          nodeX,
          isMinor,
          showSeconds,
          showLabel: showAllLabels || !isMinor,
        });
      }
    }
    
    return markers;
  }, [startTime, endTime, viewport, containerWidth, timeMapping]);
  
  // Determine if we should show dates (for long time spans)
  const showDates = useMemo(() => {
    if (!startTime || !endTime) return false;
    const diffMs = endTime.getTime() - startTime.getTime();
    return diffMs > 12 * 60 * 60 * 1000; // More than 12 hours
  }, [startTime, endTime]);
  
  // Calculate gradient bar that shows timeline extent
  const gradientBar = useMemo(() => {
    if (!startTime || !endTime || !timeMapping || timeMapping.totalXRange <= 0) return null;
    
    const { x: viewX, zoom } = viewport;
    
    // Get actual x range from the first and last positions
    const startX = 0;
    const endX = timeMapping.totalXRange;
    
    // Convert to screen coordinates
    const startScreenX = startX * zoom + viewX;
    const endScreenX = endX * zoom + viewX;
    
    // Clamp to visible area
    const barLeft = Math.max(0, startScreenX);
    const barRight = Math.min(containerWidth, endScreenX);
    const barWidth = Math.max(0, barRight - barLeft);
    
    if (barWidth <= 0) return null;
    
    return {
      left: barLeft,
      width: barWidth,
    };
  }, [startTime, endTime, viewport, containerWidth, timeMapping]);
  
  if (!startTime || !endTime) {
    return null;
  }
  
  return (
    <Box
      ref={containerRef}
      sx={{
        position: 'absolute',
        bottom: 0,
        left: 0,
        right: 0,
        height: 64,
        bgcolor: alpha(theme.palette.background.paper, 0.95),
        borderTop: `1px solid ${theme.palette.divider}`,
        zIndex: 10,
        overflow: 'hidden',
        backdropFilter: 'blur(8px)',
      }}
    >
      {/* Gradient progress bar showing timeline extent */}
      {gradientBar && (
        <Box
          sx={{
            position: 'absolute',
            top: 0,
            left: gradientBar.left,
            width: gradientBar.width,
            height: 4,
            background: `linear-gradient(to right, 
              ${alpha(theme.palette.primary.main, 0.3)},
              ${alpha(theme.palette.primary.main, 0.7)},
              ${alpha(theme.palette.primary.main, 0.3)}
            )`,
            borderRadius: 2,
          }}
        />
      )}
      
      {/* LEFT edge timestamp - always visible */}
      <Box
        sx={{
          position: 'absolute',
          top: 8,
          left: 12,
          zIndex: 3,
          bgcolor: alpha(theme.palette.background.paper, 0.95),
          px: 1,
          py: 0.5,
          borderRadius: 1,
          boxShadow: 1,
          border: `1px solid ${alpha(theme.palette.divider, 0.3)}`,
        }}
      >
        <Typography 
          variant="caption" 
          sx={{ 
            fontSize: '0.8rem',
            fontWeight: 600,
            color: 'text.primary',
            fontFamily: 'monospace',
          }}
        >
          {visibleTimeRange.leftTime?.toLocaleString([], { 
            month: 'short', 
            day: 'numeric', 
            hour: '2-digit', 
            minute: '2-digit',
            second: '2-digit',
          }) || '—'}
        </Typography>
      </Box>
      
      {/* RIGHT edge timestamp - always visible */}
      <Box
        sx={{
          position: 'absolute',
          top: 8,
          right: 64, // Leave room for zoom indicator
          zIndex: 3,
          bgcolor: alpha(theme.palette.background.paper, 0.95),
          px: 1,
          py: 0.5,
          borderRadius: 1,
          boxShadow: 1,
          border: `1px solid ${alpha(theme.palette.divider, 0.3)}`,
        }}
      >
        <Typography 
          variant="caption" 
          sx={{ 
            fontSize: '0.8rem',
            fontWeight: 600,
            color: 'text.primary',
            fontFamily: 'monospace',
          }}
        >
          {visibleTimeRange.rightTime?.toLocaleString([], { 
            month: 'short', 
            day: 'numeric', 
            hour: '2-digit', 
            minute: '2-digit',
            second: '2-digit',
          }) || '—'}
        </Typography>
      </Box>

      {/* Large gap indicator (when viewport is inside a big gap and jump controls are available) */}
      {gapIndicator && (
        <Box
          sx={{
            position: 'absolute',
            top: 8,
            left: '50%',
            transform: 'translateX(-50%)',
            zIndex: 3,
            bgcolor: 'var(--game-warning-glow)',
            px: 1.25,
            py: 0.5,
            borderRadius: 999,
            border: `1px solid ${alpha(theme.palette.warning.main, 0.4)}`,
            boxShadow: 1,
          }}
        >
          <Typography variant="caption" sx={{ fontSize: '0.75rem', fontWeight: 700, color: 'text.primary' }}>
            Gap: {new Date(gapIndicator.fromMs).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} →{' '}
            {new Date(gapIndicator.toMs).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} ({gapIndicator.label})
          </Typography>
        </Box>
      )}
      
      {/* Tick marks and labels */}
      <Box sx={{ position: 'absolute', top: 26, left: 0, right: 0, bottom: 0 }}>
        {timeMarkers.map((marker, idx) => (
          <Box
            key={idx}
            sx={{
              position: 'absolute',
              left: marker.screenX,
              top: 0,
              transform: 'translateX(-50%)',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
            }}
          >
            {/* Tick line */}
            <Box
              sx={{
                width: marker.isMinor ? 1 : 2,
                height: marker.isMinor ? 12 : 18,
                bgcolor: marker.isMinor 
                  ? alpha(theme.palette.text.secondary, 0.3)
                  : alpha(theme.palette.primary.main, 0.7),
                borderRadius: 1,
              }}
            />
            
            {/* Time label */}
            {marker.showLabel && (
              <Typography
                variant="caption"
                sx={{
                  fontSize: marker.isMinor ? '0.65rem' : '0.72rem',
                  color: 'text.secondary',
                  whiteSpace: 'nowrap',
                  mt: 0.5,
                  bgcolor: alpha(theme.palette.background.paper, 0.8),
                  px: 0.5,
                  borderRadius: 0.5,
                }}
              >
                {formatTimeLabel(marker.time, showDates, marker.showSeconds)}
              </Typography>
            )}
          </Box>
        ))}
      </Box>
      
      {/* Edge gradient fades - positioned UNDER the timestamps */}
      <Box
        sx={{
          position: 'absolute',
          left: 0,
          top: 28, // Start below timestamp
          bottom: 0,
          width: 60,
          background: `linear-gradient(to right, ${alpha(theme.palette.background.paper, 1)}, ${alpha(theme.palette.background.paper, 0)})`,
          pointerEvents: 'none',
          zIndex: 1,
        }}
      />
      <Box
        sx={{
          position: 'absolute',
          right: 0,
          top: 28, // Start below timestamp
          bottom: 0,
          width: 60,
          background: `linear-gradient(to left, ${alpha(theme.palette.background.paper, 1)}, ${alpha(theme.palette.background.paper, 0)})`,
          pointerEvents: 'none',
          zIndex: 1,
        }}
      />
      
      {/* Zoom indicator */}
      <Box
        sx={{
          position: 'absolute',
          top: 6,
          right: 8,
          zIndex: 2,
        }}
      >
        <Typography 
          variant="caption" 
          sx={{ 
            fontSize: '0.7rem',
            color: 'text.secondary',
            bgcolor: alpha(theme.palette.background.paper, 0.9),
            px: 0.5,
            borderRadius: 0.5,
          }}
        >
          {(viewport.zoom * 100).toFixed(0)}%
        </Typography>
      </Box>
    </Box>
  );
};

export default TimeAxis;
