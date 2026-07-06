import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { SkillExecuteResponse, SkillExecution } from '../../../types/skills'
import { SkillExecutionOutput } from '../SkillExecutionOutput'
/**
 * Tests for SkillExecutionOutput Component
 *
 * Tests rendering of skill execution results with different states,
 * markdown output, and metrics display.
 */



// Create a test theme
const theme = createTheme({
  palette: {
    mode: 'dark',
  },
});

// Wrapper component with theme
const TestWrapper = ({ children }: { children: React.ReactNode }) => (
  <ThemeProvider theme={theme}>{children}</ThemeProvider>
);

// Mock execution data
const mockExecution: SkillExecution = {
  id: 1,
  skill_id: 1,
  skill_version: '1.0.0',
  ecosystem_id: 1,
  agent_id: null,
  conversation_id: null,
  user_id: 1,
  input_parameters: { input: 'test value' },
  resolved_prompt: 'Test prompt with test value',
  status: 'completed',
  output: '# Test Output\n\nThis is **markdown** content.',
  error_message: null,
  started_at: '2024-01-01T00:00:00Z',
  completed_at: '2024-01-01T00:00:01Z',
  duration_ms: 1000,
  input_tokens: 50,
  output_tokens: 100,
  total_cost_usd: 0.001,
};

const mockResponse: SkillExecuteResponse = {
  execution_id: 1,
  status: 'completed',
  output: '## Response\n\nTest response output.',
  resolved_prompt: 'Resolved prompt text',
  duration_ms: 500,
  input_tokens: 25,
  output_tokens: 50,
  total_cost_usd: 0.0005,
  error_message: null,
};

describe('SkillExecutionOutput', () => {
  describe('Rendering states', () => {
    it('renders nothing when no execution or response provided', () => {
      const { container } = render(
        <TestWrapper>
          <SkillExecutionOutput />
        </TestWrapper>
      );
      expect(container.firstChild).toBeNull();
    });

    it('renders loading state', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput loading={true} />
        </TestWrapper>
      );
      expect(screen.getByText(/executing skill/i)).toBeInTheDocument();
    });

    it('renders execution data', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} />
        </TestWrapper>
      );
      expect(screen.getByText(/execution output/i)).toBeInTheDocument();
      expect(screen.getByText(/completed/i)).toBeInTheDocument();
    });

    it('renders response data', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput response={mockResponse} />
        </TestWrapper>
      );
      expect(screen.getByText(/execution output/i)).toBeInTheDocument();
    });
  });

  describe('Status indicators', () => {
    it('shows completed status with success chip', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} />
        </TestWrapper>
      );
      expect(screen.getByText(/completed/i)).toBeInTheDocument();
    });

    it('shows failed status with error message', () => {
      const failedExecution: SkillExecution = {
        ...mockExecution,
        status: 'failed',
        output: null,
        error_message: 'Something went wrong',
      };
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={failedExecution} />
        </TestWrapper>
      );
      expect(screen.getByText(/failed/i)).toBeInTheDocument();
      expect(screen.getByText(/something went wrong/i)).toBeInTheDocument();
    });

    it('shows pending status with waiting message', () => {
      const pendingExecution: SkillExecution = {
        ...mockExecution,
        status: 'pending',
        output: null,
      };
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={pendingExecution} />
        </TestWrapper>
      );
      expect(screen.getByText(/pending/i)).toBeInTheDocument();
    });

    it('shows running status with loading indicator', () => {
      const runningExecution: SkillExecution = {
        ...mockExecution,
        status: 'running',
        output: null,
      };
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={runningExecution} />
        </TestWrapper>
      );
      expect(screen.getByText(/running/i)).toBeInTheDocument();
    });
  });

  describe('Metrics display', () => {
    it('shows duration when provided', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showMetrics={true} />
        </TestWrapper>
      );
      expect(screen.getByText(/1000ms/)).toBeInTheDocument();
    });

    it('shows token counts when provided', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showMetrics={true} />
        </TestWrapper>
      );
      expect(screen.getByText(/50 in \/ 100 out/)).toBeInTheDocument();
    });

    it('shows cost when provided', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showMetrics={true} />
        </TestWrapper>
      );
      expect(screen.getByText(/\$0\.0010/)).toBeInTheDocument();
    });

    it('hides metrics when showMetrics is false', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showMetrics={false} />
        </TestWrapper>
      );
      expect(screen.queryByText(/duration/i)).not.toBeInTheDocument();
    });
  });

  describe('Resolved prompt section', () => {
    it('shows resolved prompt toggle when enabled', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showResolvedPrompt={true} />
        </TestWrapper>
      );
      expect(screen.getByText(/resolved prompt/i)).toBeInTheDocument();
    });

    it('hides resolved prompt when disabled', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showResolvedPrompt={false} />
        </TestWrapper>
      );
      expect(screen.queryByText(/resolved prompt/i)).not.toBeInTheDocument();
    });

    it('expands resolved prompt on click', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} showResolvedPrompt={true} />
        </TestWrapper>
      );
      const toggle = screen.getByText(/resolved prompt/i);
      fireEvent.click(toggle);
      expect(screen.getByText(/test prompt with test value/i)).toBeInTheDocument();
    });
  });

  describe('Output content', () => {
    it('renders markdown output', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} />
        </TestWrapper>
      );
      // The markdown should be rendered
      expect(screen.getByText(/test output/i)).toBeInTheDocument();
    });

    it('shows empty state for running execution', () => {
      const runningExecution: SkillExecution = {
        ...mockExecution,
        status: 'running',
        output: null,
      };
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={runningExecution} />
        </TestWrapper>
      );
      expect(screen.getByText(/executing/i)).toBeInTheDocument();
    });
  });

  describe('Copy functionality', () => {
    it('shows copy button when output exists', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} />
        </TestWrapper>
      );
      // The copy button should be in the document
      const copyButton = screen.getByRole('button', { name: /copy/i });
      expect(copyButton).toBeInTheDocument();
    });
  });

  describe('Compact mode', () => {
    it('renders in compact mode', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} compact={true} />
        </TestWrapper>
      );
      // Component should render without errors in compact mode
      expect(screen.getByText(/execution output/i)).toBeInTheDocument();
    });
  });

  describe('Custom title', () => {
    it('uses custom title when provided', () => {
      render(
        <TestWrapper>
          <SkillExecutionOutput execution={mockExecution} title="Custom Title" />
        </TestWrapper>
      );
      expect(screen.getByText(/custom title/i)).toBeInTheDocument();
    });
  });
});
