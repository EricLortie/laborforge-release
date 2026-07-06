import React, { useEffect, useRef, useState } from 'react'

/**
 * Polite, screen-reader-only announcements for the chat response lifecycle.
 *
 * Announces "Assistant is responding…" when a turn starts and "Response ready"
 * when it finishes — deliberately NOT the streaming text itself. Putting
 * aria-live on the token stream re-announces every token as it arrives (the
 * single most common chatbot accessibility failure); a status region that
 * changes only at the lifecycle boundaries gives blind users the state they
 * need without a torrent of speech.
 */

const srOnly: React.CSSProperties = {
  position: 'absolute',
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  whiteSpace: 'nowrap',
  border: 0,
}

export interface ChatA11yStatusProps {
  /** True while a response is being generated (streaming or awaiting first token). */
  busy: boolean
  /** Optional overrides for the announced phrases. */
  respondingLabel?: string
  readyLabel?: string
}

export function ChatA11yStatus({
  busy,
  respondingLabel = 'Assistant is responding…',
  readyLabel = 'Response ready',
}: ChatA11yStatusProps) {
  const [status, setStatus] = useState('')
  const prevBusyRef = useRef(false)

  useEffect(() => {
    if (busy && !prevBusyRef.current) {
      setStatus(respondingLabel)
    } else if (!busy && prevBusyRef.current) {
      setStatus(readyLabel)
    }
    prevBusyRef.current = busy
  }, [busy, respondingLabel, readyLabel])

  return (
    <div role="status" aria-live="polite" style={srOnly}>
      {status}
    </div>
  )
}

export default ChatA11yStatus
