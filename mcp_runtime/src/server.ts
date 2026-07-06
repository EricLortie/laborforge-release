/**
 * MCP Runtime Gateway
 * 
 * Spawns and manages stdio-based MCP servers (Node.js/npx),
 * exposing them via HTTP/SSE for the Python API to connect to.
 * 
 * Architecture:
 * - Python client_manager connects via SSE transport
 * - This gateway spawns npx processes and proxies MCP protocol
 * - Stateless, lightweight, single responsibility
 */

import express, { Request, Response } from 'express';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { SSEServerTransport } from '@modelcontextprotocol/sdk/server/sse.js';
import { spawn, ChildProcess } from 'child_process';

const app = express();
app.use(express.json());

interface MCPServerConfig {
  command: string;
  args: string[];
  env?: Record<string, string>;
}

interface ManagedServer {
  client: Client;
  transport: StdioClientTransport;
  process: ChildProcess;
  createdAt: Date;
  lastUsed: Date;
}

// Registry of active MCP server connections
const serverRegistry = new Map<string, ManagedServer>();

// Fallback server configurations (used when client doesn't provide command)
// Most servers should be configured dynamically via the request body
const MCP_CONFIGS: Record<string, MCPServerConfig> = {
  // NOTE: HeyGen MCP server integration is incomplete - package location/requirements unclear
  // heygen: {
  //   command: 'npx',
  //   args: ['-y', 'github:HeyGen-Official/heygen-mcp'],
  //   env: {}
  // },
  firecrawl: {
    command: 'npx',
    args: ['-y', '@mendable/firecrawl-mcp-server'],
    env: {}
  },
  // Microsoft's official Playwright MCP server. Spawned when the Python
  // ``browser`` MCP router needs to drive a real browser (browser_fill,
  // browser_click, navigate_to_page, browser_screenshot, etc.). The
  // Dockerfile pre-installs chromium + system deps so the first browser
  // action doesn't trigger a ~5-min binary download.
  //
  //   --headless              : no display in container
  //   --browser chromium      : matches what we install in the Dockerfile
  //   --isolated              : clean profile per spawn; persistence is
  //                             handled at the Python BrowserSession layer
  //   --ignore-https-errors   : accept self-signed certs (dev only —
  //                             gated on MCP_PLAYWRIGHT_IGNORE_HTTPS_ERRORS=1
  //                             below). The dev stack serves
  //                             ``https://laborforge.localhost`` with a
  //                             self-signed cert, which Chromium refuses
  //                             by default. Without this flag any
  //                             agent-driven self-discovery flow
  //                             (``get_platform_urls`` → ``browse_url``)
  //                             fails at TLS validation. Production
  //                             deployments leave the flag unset so
  //                             agents get the same strict cert
  //                             validation a human browser would.
  //
  // PW_TEST_SCREENSHOT_NO_FONTS_READY (env, not CLI): playwright-core
  // gates the in-screenshot ``await document.fonts.ready`` step on the
  // *absence* of this env var (see playwright-core coreBundle.js
  // ``if (!process.env.PW_TEST_SCREENSHOT_NO_FONTS_READY)`` — the
  // surrounding ``progress2.log("waiting for fonts to load...")`` is
  // exactly the line that prints when the dev-stack SPA times out
  // against ``--timeout-action 5000ms``. There's no @playwright/mcp
  // CLI flag for it, so we set the env var on the spawned process
  // when ``MCP_PLAYWRIGHT_NO_WAIT_FOR_FONTS=1``. Same gated-opt-in
  // pattern as ``--ignore-https-errors``: dev sets it (capturing the
  // page-as-rendered-now beats blocking on webfonts that may never
  // resolve from inside the container), prod leaves it unset so
  // captures wait for font-shift like a human would see.
  playwright: {
    command: 'npx',
    args: (() => {
      const base = ['-y', '@playwright/mcp', '--headless', '--browser', 'chromium', '--isolated'];
      if ((process.env.MCP_PLAYWRIGHT_IGNORE_HTTPS_ERRORS || '').trim() === '1') {
        base.push('--ignore-https-errors');
      }
      return base;
    })(),
    env: (() => {
      const env: Record<string, string> = {};
      if ((process.env.MCP_PLAYWRIGHT_NO_WAIT_FOR_FONTS || '').trim() === '1') {
        env.PW_TEST_SCREENSHOT_NO_FONTS_READY = '1';
      }
      return env;
    })()
  }
};

/**
 * Parse an install_command string into command and args
 * Example: "npx -y @modelcontextprotocol/server-github" -> { command: "npx", args: ["-y", "@modelcontextprotocol/server-github"] }
 */
function parseInstallCommand(installCommand: string): MCPServerConfig {
  const parts = installCommand.trim().split(/\s+/);
  const command = parts[0];
  const args = parts.slice(1);
  return { command, args, env: {} };
}

/**
 * Spawn an MCP server process and create a client connection
 */
async function spawnMCPServer(
  serverName: string,
  config: MCPServerConfig,
  secrets: Record<string, string> = {}
): Promise<ManagedServer> {
  console.log(`[MCP-Runtime] Spawning ${serverName} with command: ${config.command} ${config.args.join(' ')}`);
  
  // Merge secrets into environment
  const env: Record<string, string> = {
    ...(Object.fromEntries(
      Object.entries(process.env).filter(([_, v]) => v !== undefined)
    ) as Record<string, string>),
    ...config.env,
    ...secrets
  };
  
  // Create stdio transport
  const transport = new StdioClientTransport({
    command: config.command,
    args: config.args,
    env
  });
  
  // Create MCP client
  const client = new Client({
    name: `laborforge-mcp-runtime-${serverName}`,
    version: '1.0.0'
  }, {
    capabilities: {}
  });
  
  // Connect to the MCP server
  await client.connect(transport);
  console.log(`[MCP-Runtime] Successfully connected to ${serverName}`);
  
  return {
    client,
    transport,
    process: (transport as any)._process,
    createdAt: new Date(),
    lastUsed: new Date()
  };
}

/**
 * Get or create an MCP server connection
 *
 * Supports dynamic server configuration: if install_command is provided,
 * it will be used to spawn the server. Otherwise falls back to MCP_CONFIGS.
 */
async function getOrCreateServer(
  instanceId: string,
  serverName: string,
  secrets: Record<string, string> = {},
  installCommand?: string
): Promise<ManagedServer> {
  const key = `${instanceId}-${serverName}`;

  // Check if already running
  let managed = serverRegistry.get(key);

  if (managed) {
    managed.lastUsed = new Date();
    return managed;
  }

  // Determine config: dynamic (from request) or static (from MCP_CONFIGS)
  let config: MCPServerConfig;

  if (installCommand) {
    // Dynamic config from request body (registry-sourced servers)
    config = parseInstallCommand(installCommand);
    console.log(`[MCP-Runtime] Using dynamic config for ${serverName}: ${installCommand}`);
  } else if (MCP_CONFIGS[serverName]) {
    // Static fallback config
    config = MCP_CONFIGS[serverName];
    console.log(`[MCP-Runtime] Using static config for ${serverName}`);
  } else {
    throw new Error(`Unknown MCP server: ${serverName}. Provide install_command for dynamic servers.`);
  }

  managed = await spawnMCPServer(serverName, config, secrets);
  serverRegistry.set(key, managed);

  return managed;
}

/**
 * Health check endpoint
 */
app.get('/health', (req: Request, res: Response) => {
  res.json({
    status: 'healthy',
    service: 'MCP Runtime Gateway',
    activeServers: serverRegistry.size,
    supportedServers: Object.keys(MCP_CONFIGS)
  });
});

/**
 * Extract multi-tenant context headers from request.
 * These are set by MCP client manager from JWT claims.
 */
function extractTenantContext(req: Request): Record<string, string> {
  const context: Record<string, string> = {};

  // Extract all tenant context headers and convert to environment variables
  // The spawned MCP server can read these for multi-tenant operations
  const ecosystemId = req.headers['x-ecosystem-id'];
  const agentId = req.headers['x-agent-id'];
  const userId = req.headers['x-user-id'];
  const conversationId = req.headers['x-conversation-id'];
  const platformScope = req.headers['x-platform-scope'];

  if (ecosystemId) context['LABORFORGE_ECOSYSTEM_ID'] = String(ecosystemId);
  if (agentId) context['LABORFORGE_AGENT_ID'] = String(agentId);
  if (userId) context['LABORFORGE_USER_ID'] = String(userId);
  if (conversationId) context['LABORFORGE_CONVERSATION_ID'] = String(conversationId);
  if (platformScope) context['LABORFORGE_PLATFORM_SCOPE'] = String(platformScope);

  return context;
}

/**
 * List available tools from an MCP server
 *
 * POST /mcp/:serverName/tools
 * Body: {
 *   instance_id: number,
 *   secrets: { GITHUB_TOKEN: "..." },
 *   install_command?: string  // Optional: "npx -y @modelcontextprotocol/server-github"
 * }
 * Headers: X-Ecosystem-ID, X-Agent-ID, etc. (multi-tenant context)
 *
 * The install_command enables dynamic server configuration from the registry.
 * If not provided, falls back to static MCP_CONFIGS.
 */
app.post('/mcp/:serverName/tools', async (req: Request, res: Response) => {
  const { serverName } = req.params;
  const { instance_id, secrets = {}, install_command } = req.body;

  // Extract tenant context from headers and merge with secrets
  // This ensures spawned MCP servers have access to tenant context
  const tenantContext = extractTenantContext(req);
  const secretsWithContext = { ...secrets, ...tenantContext };

  try {
    console.log(`[MCP-Runtime] Discovering tools for ${serverName} (instance: ${instance_id}, ecosystem: ${tenantContext['LABORFORGE_ECOSYSTEM_ID'] || 'N/A'}, dynamic: ${!!install_command})`);

    const managed = await getOrCreateServer(instance_id, serverName, secretsWithContext, install_command);
    const tools = await managed.client.listTools();

    console.log(`[MCP-Runtime] Discovered ${tools.tools.length} tools from ${serverName}`);

    res.json({
      success: true,
      tools: tools.tools.map(tool => ({
        name: tool.name,
        description: tool.description,
        inputSchema: tool.inputSchema
      }))
    });
  } catch (error: any) {
    console.error(`[MCP-Runtime] Error discovering tools:`, error);
    res.status(500).json({
      success: false,
      error: error.message
    });
  }
});

/**
 * Call a tool on an MCP server
 *
 * POST /mcp/:serverName/call
 * Body: {
 *   instance_id: number,
 *   tool_name: string,
 *   arguments: object,
 *   secrets: { GITHUB_TOKEN: "..." },
 *   install_command?: string  // Optional: "npx -y @modelcontextprotocol/server-github"
 * }
 * Headers: X-Ecosystem-ID, X-Agent-ID, etc. (multi-tenant context)
 *
 * The install_command enables dynamic server configuration from the registry.
 * If not provided, falls back to static MCP_CONFIGS.
 */
app.post('/mcp/:serverName/call', async (req: Request, res: Response) => {
  const { serverName } = req.params;
  const { instance_id, tool_name, arguments: args, secrets = {}, install_command } = req.body;

  // Extract tenant context from headers and merge with secrets
  // This ensures spawned MCP servers have access to tenant context
  const tenantContext = extractTenantContext(req);
  const secretsWithContext = { ...secrets, ...tenantContext };

  try {
    console.log(`[MCP-Runtime] Calling tool ${tool_name} on ${serverName} (ecosystem: ${tenantContext['LABORFORGE_ECOSYSTEM_ID'] || 'N/A'}, dynamic: ${!!install_command})`);

    const managed = await getOrCreateServer(instance_id, serverName, secretsWithContext, install_command);
    const result = await managed.client.callTool({
      name: tool_name,
      arguments: args
    });

    console.log(`[MCP-Runtime] Tool call succeeded`);

    res.json({
      success: true,
      result: result.content
    });
  } catch (error: any) {
    console.error(`[MCP-Runtime] Error calling tool:`, error);
    res.status(500).json({
      success: false,
      error: error.message
    });
  }
});

/**
 * List available resources from an MCP server
 *
 * POST /mcp/:serverName/resources
 * Body: { instance_id, secrets, install_command? }
 */
app.post('/mcp/:serverName/resources', async (req: Request, res: Response) => {
  const { serverName } = req.params;
  const { instance_id, secrets = {}, install_command } = req.body;

  const tenantContext = extractTenantContext(req);
  const secretsWithContext = { ...secrets, ...tenantContext };

  try {
    console.log(`[MCP-Runtime] Discovering resources for ${serverName} (instance: ${instance_id}, dynamic: ${!!install_command})`);

    const managed = await getOrCreateServer(instance_id, serverName, secretsWithContext, install_command);
    const resources = await managed.client.listResources();

    console.log(`[MCP-Runtime] Discovered ${resources.resources.length} resources from ${serverName}`);

    res.json({
      success: true,
      resources: resources.resources.map(r => ({
        uri: r.uri,
        name: r.name,
        description: r.description,
        mimeType: r.mimeType
      }))
    });
  } catch (error: any) {
    console.error(`[MCP-Runtime] Error discovering resources:`, error);
    res.status(500).json({
      success: false,
      error: error.message
    });
  }
});

/**
 * Read a specific resource from an MCP server
 *
 * POST /mcp/:serverName/resources/read
 * Body: { instance_id, uri, secrets, install_command? }
 */
app.post('/mcp/:serverName/resources/read', async (req: Request, res: Response) => {
  const { serverName } = req.params;
  const { instance_id, uri, secrets = {}, install_command } = req.body;

  const tenantContext = extractTenantContext(req);
  const secretsWithContext = { ...secrets, ...tenantContext };

  try {
    console.log(`[MCP-Runtime] Reading resource ${uri} from ${serverName}`);

    const managed = await getOrCreateServer(instance_id, serverName, secretsWithContext, install_command);
    const result = await managed.client.readResource({ uri });

    res.json({
      success: true,
      contents: result.contents
    });
  } catch (error: any) {
    console.error(`[MCP-Runtime] Error reading resource:`, error);
    res.status(500).json({
      success: false,
      error: error.message
    });
  }
});

/**
 * List available prompts from an MCP server
 *
 * POST /mcp/:serverName/prompts
 * Body: { instance_id, secrets, install_command? }
 */
app.post('/mcp/:serverName/prompts', async (req: Request, res: Response) => {
  const { serverName } = req.params;
  const { instance_id, secrets = {}, install_command } = req.body;

  const tenantContext = extractTenantContext(req);
  const secretsWithContext = { ...secrets, ...tenantContext };

  try {
    console.log(`[MCP-Runtime] Discovering prompts for ${serverName} (instance: ${instance_id}, dynamic: ${!!install_command})`);

    const managed = await getOrCreateServer(instance_id, serverName, secretsWithContext, install_command);
    const prompts = await managed.client.listPrompts();

    console.log(`[MCP-Runtime] Discovered ${prompts.prompts.length} prompts from ${serverName}`);

    res.json({
      success: true,
      prompts: prompts.prompts.map(p => ({
        name: p.name,
        description: p.description,
        arguments: p.arguments
      }))
    });
  } catch (error: any) {
    console.error(`[MCP-Runtime] Error discovering prompts:`, error);
    res.status(500).json({
      success: false,
      error: error.message
    });
  }
});

/**
 * Get a specific prompt from an MCP server
 *
 * POST /mcp/:serverName/prompts/get
 * Body: { instance_id, prompt_name, arguments, secrets, install_command? }
 */
app.post('/mcp/:serverName/prompts/get', async (req: Request, res: Response) => {
  const { serverName } = req.params;
  const { instance_id, prompt_name, arguments: args = {}, secrets = {}, install_command } = req.body;

  const tenantContext = extractTenantContext(req);
  const secretsWithContext = { ...secrets, ...tenantContext };

  try {
    console.log(`[MCP-Runtime] Getting prompt ${prompt_name} from ${serverName}`);

    const managed = await getOrCreateServer(instance_id, serverName, secretsWithContext, install_command);
    const result = await managed.client.getPrompt({ name: prompt_name, arguments: args });

    res.json({
      success: true,
      messages: result.messages,
      description: result.description
    });
  } catch (error: any) {
    console.error(`[MCP-Runtime] Error getting prompt:`, error);
    res.status(500).json({
      success: false,
      error: error.message
    });
  }
});

/**
 * Cleanup inactive connections
 */
setInterval(() => {
  const now = new Date();
  const IDLE_TIMEOUT_MS = 5 * 60 * 1000; // 5 minutes
  
  for (const [key, managed] of serverRegistry.entries()) {
    const idleTime = now.getTime() - managed.lastUsed.getTime();
    
    if (idleTime > IDLE_TIMEOUT_MS) {
      console.log(`[MCP-Runtime] Cleaning up idle connection: ${key}`);
      managed.client.close();
      managed.process?.kill();
      serverRegistry.delete(key);
    }
  }
}, 60 * 1000); // Check every minute

/**
 * Graceful shutdown
 */
process.on('SIGTERM', () => {
  console.log('[MCP-Runtime] Shutting down...');
  
  for (const [key, managed] of serverRegistry.entries()) {
    console.log(`[MCP-Runtime] Closing connection: ${key}`);
    managed.client.close();
    managed.process?.kill();
  }
  
  process.exit(0);
});

// Start server
const PORT = process.env.MCP_RUNTIME_PORT || 8090;
app.listen(PORT, () => {
  console.log(`[MCP-Runtime] Gateway listening on port ${PORT}`);
  console.log(`[MCP-Runtime] Supported MCP servers:`, Object.keys(MCP_CONFIGS));
});

