#!/usr/bin/env python3
"""
scripts/scaffold_full_ui.py

Advanced scaffold for a React+Vite frontend for LaborForge, with
shared components (Layout, DataTable, forms, chat, debate), API layer,
and Docker integration:

1. frontend/
   ├─ .env
   ├─ package.json
   ├─ vite.config.ts
   ├─ tsconfig.json
   ├─ src/
      ├─ main.tsx
      ├─ App.tsx
      ├─ api/
      │   └─ index.ts
      ├─ components/
      │   ├─ Layout.tsx
      │   ├─ Sidebar.tsx
      │   ├─ DataTable.tsx
      │   ├─ AgentForm.tsx
      │   ├─ ChatWindow.tsx
      │   └─ DebateWindow.tsx
      └─ pages/
          ├─ AgentsPage.tsx
          ├─ ChatPage.tsx
          ├─ DebatePage.tsx
          ├─ TasksPage.tsx
          ├─ MemoryPage.tsx
          ├─ AnalyticsPage.tsx
          └─ SettingsPage.tsx

2. docker/Dockerfile.frontend

3. Patch docker/docker-compose.yml to add a `frontend` service
"""

import textwrap
from pathlib import Path

FILES = {
    # ─── FRONTEND ENV ───────────────────────────────────────────────────
    "frontend/.env": textwrap.dedent("""
        VITE_API_URL=http://localhost:8000
    """),

    # ─── PACKAGE.JSON ──────────────────────────────────────────────────
    "frontend/package.json": textwrap.dedent("""
    {
      "name": "laborforge-ui",
      "version": "0.1.0",
      "private": true,
      "scripts": {
        "dev": "vite",
        "build": "vite build",
        "preview": "vite preview"
      },
      "dependencies": {
        "axios": "^0.27.2",
        "react": "^18.2.0",
        "react-dom": "^18.2.0",
        "react-router-dom": "^6.3.0",
        "@mui/material": "^5.6.0",
        "@mui/icons-material": "^5.6.0",
        "@emotion/react": "^11.8.2",
        "@emotion/styled": "^11.8.1",
        "@tanstack/react-query": "^4.0.0"
      },
      "devDependencies": {
        "vite": "^4.0.0",
        "@vitejs/plugin-react": "^3.0.0",
        "typescript": "^4.7.2"
      }
    }
    """),

    # ─── VITE CONFIG ───────────────────────────────────────────────────
    "frontend/vite.config.ts": textwrap.dedent("""
    import { defineConfig } from 'vite'
    import react from '@vitejs/plugin-react'

    export default defineConfig({
      plugins: [react()],
      server: {
        host: true,
        port: 3000,
      },
      define: {
        'process.env': {}
      }
    })
    """),

    # ─── TSCONFIG ───────────────────────────────────────────────────────
    "frontend/tsconfig.json": textwrap.dedent("""
    {
      "compilerOptions": {
        "target": "esnext",
        "useDefineForClassFields": true,
        "lib": ["dom", "dom.iterable", "esnext"],
        "skipLibCheck": true,
        "esModuleInterop": false,
        "allowSyntheticDefaultImports": true,
        "strict": true,
        "forceConsistentCasingInFileNames": true,
        "module": "esnext",
        "moduleResolution": "node",
        "resolveJsonModule": true,
        "isolatedModules": true,
        "noEmit": true,
        "jsx": "react-jsx"
      },
      "include": ["src"]
    }
    """),

    # ─── ENTRYPOINT ────────────────────────────────────────────────────
    "frontend/src/main.tsx": textwrap.dedent("""
    import React from 'react'
    import ReactDOM from 'react-dom/client'
    import { BrowserRouter } from 'react-router-dom'
    import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
    import App from './App'
    import './index.css'

    const queryClient = new QueryClient()

    ReactDOM.createRoot(document.getElementById('root')!).render(
      <React.StrictMode>
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </QueryClientProvider>
      </React.StrictMode>
    )
    """),

    # ─── ROOT APP ──────────────────────────────────────────────────────
    "frontend/src/App.tsx": textwrap.dedent("""
    import React from 'react'
    import { Routes, Route, Navigate } from 'react-router-dom'
    import Layout from './components/Layout'
    import AgentsPage from './pages/AgentsPage'
    import ChatPage from './pages/ChatPage'
    import DebatePage from './pages/DebatePage'
    import TasksPage from './pages/TasksPage'
    import MemoryPage from './pages/MemoryPage'
    import AnalyticsPage from './pages/AnalyticsPage'
    import SettingsPage from './pages/SettingsPage'

    export default function App() {
      return (
        <Layout>
          <Routes>
            <Route path="/agents" element={<AgentsPage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/debates" element={<DebatePage />} />
            <Route path="/tasks" element={<TasksPage />} />
            <Route path="/memory" element={<MemoryPage />} />
            <Route path="/analytics" element={<AnalyticsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/agents" replace />} />
          </Routes>
        </Layout>
      )
    }
    """),

    # ─── API LAYER ─────────────────────────────────────────────────────
    "frontend/src/api/index.ts": textwrap.dedent("""
    import axios from 'axios'

    const api = axios.create({
      baseURL: import.meta.env.VITE_API_URL,
    })

    export const getAgents    = () => api.get('/agents')
    export const createAgent  = (data: any)  => api.post('/agents', data)
    export const updateAgent  = (id: string, data: any) => api.put(`/agents/${id}`, data)
    export const deleteAgent  = (id: string) => api.delete(`/agents/${id}`)
    """),

    # ─── SHARED LAYOUT ─────────────────────────────────────────────────
    "frontend/src/components/Layout.tsx": textwrap.dedent("""
    import React from 'react'
    import Sidebar from './Sidebar'
    import { Box } from '@mui/material'

    export default function Layout({ children }: { children: React.ReactNode }) {
      return (
        <Box sx={{ display: 'flex', height: '100vh' }}>
          <Sidebar />
          <Box component="main" sx={{ flexGrow: 1, p: 2, overflow: 'auto' }}>
            {children}
          </Box>
        </Box>
      )
    }
    """),

    # ─── SIDEBAR ───────────────────────────────────────────────────────
    "frontend/src/components/Sidebar.tsx": textwrap.dedent("""
    import React from 'react'
    import { NavLink } from 'react-router-dom'
    import { Drawer, List, ListItemButton, ListItemText, Toolbar } from '@mui/material'

    const drawerWidth = 240

    export default function Sidebar() {
      return (
        <Drawer
          variant="permanent"
          sx={{
            width: drawerWidth,
            flexShrink: 0,
            '& .MuiDrawer-paper': { width: drawerWidth, boxSizing: 'border-box' }
          }}
        >
          <Toolbar />
          <List>
            {[
              { text: 'Agents',   path: '/agents' },
              { text: 'Chat',     path: '/chat' },
              { text: 'Debates',  path: '/debates' },
              { text: 'Tasks',    path: '/tasks' },
              { text: 'Memory',   path: '/memory' },
              { text: 'Analytics',path: '/analytics' },
              { text: 'Settings', path: '/settings' },
            ].map((item) => (
              <ListItemButton key={item.text} component={NavLink} to={item.path}>
                <ListItemText primary={item.text} />
              </ListItemButton>
            ))}
          </List>
        </Drawer>
      )
    }
    """),

    # ─── GENERIC DATA TABLE ────────────────────────────────────────────
    "frontend/src/components/DataTable.tsx": textwrap.dedent("""
    import React from 'react'
    import {
      Table, TableHead, TableBody, TableRow, TableCell,
      TableContainer, Paper
    } from '@mui/material'

    export default function DataTable({
      columns,
      rows
    }: {
      columns: { field: string; headerName: string }[];
      rows: Record<string, any>[];
    }) {
      return (
        <TableContainer component={Paper}>
          <Table size="small">
            <TableHead>
              <TableRow>
                {columns.map((col) => (
                  <TableCell key={col.field}>{col.headerName}</TableCell>
                ))}
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((row, i) => (
                <TableRow key={i}>
                  {columns.map((col) => (
                    <TableCell key={col.field}>
                      {String(row[col.field])}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )
    }
    """),

    # ─── AGENT FORM ────────────────────────────────────────────────────
    "frontend/src/components/AgentForm.tsx": textwrap.dedent("""
    import React, { useState, useEffect } from 'react'
    import {
      Box, TextField, Button, Switch, FormControlLabel, Typography
    } from '@mui/material'

    export default function AgentForm({
      initialData = {},
      onSubmit
    }: {
      initialData?: any;
      onSubmit: (data: any) => void;
    }) {
      const [form, setForm] = useState({
        id:       initialData.id       || '',
        name:     initialData.name     || '',
        persona:  initialData.persona  || '',
        provider: initialData.provider || '',
        enabled:  initialData.enabled  || false,
      })

      useEffect(() => { setForm({ ...form, ...initialData }) }, [initialData])

      const handle = (key: string) => (e: any) => {
        const val = key === 'enabled' ? e.target.checked : e.target.value
        setForm(f => ({ ...f, [key]: val }))
      }

      const submit = () => onSubmit(form)

      return (
        <Box component="form" sx={{ '& > *': { m: 1, width: '25ch' } }}>
          <Typography variant="h6">Agent</Typography>
          <TextField label="ID"       value={form.id}       onChange={handle('id')} fullWidth />
          <TextField label="Name"     value={form.name}     onChange={handle('name')} fullWidth />
          <TextField label="Persona"  value={form.persona}  onChange={handle('persona')} fullWidth />
          <TextField label="Provider" value={form.provider} onChange={handle('provider')} fullWidth />
          <FormControlLabel
            control={<Switch checked={form.enabled} onChange={handle('enabled')} />}
            label="Enabled"
          />
          <Button variant="contained" onClick={submit}>Save</Button>
        </Box>
      )
    }
    """),

    # ─── CHAT WINDOW ───────────────────────────────────────────────────
    "frontend/src/components/ChatWindow.tsx": textwrap.dedent("""
    import React, { useState } from 'react'
    import {
      Box, TextField, Button, Paper, List, ListItem, ListItemText
    } from '@mui/material'

    export default function ChatWindow({ agentId }: { agentId: string }) {
      const [messages, setMessages] = useState<{ sender: string; text: string }[]>([])
      const [input, setInput] = useState('')

      const sendMessage = async () => {
        if (!input) return
        setMessages(ms => [...ms, { sender: 'You', text: input }])
        // TODO: call API: /agents/{agentId}/chat
        setTimeout(() => {
          setMessages(ms => [...ms, { sender: agentId, text: '...' }])
        }, 500)
        setInput('')
      }

      return (
        <Box>
          <Paper sx={{ maxHeight: 300, overflow: 'auto', mb: 1 }}>
            <List>
              {messages.map((m, i) => (
                <ListItem key={i}>
                  <ListItemText primary={`${m.sender}: ${m.text}`} />
                </ListItem>
              ))}
            </List>
          </Paper>
          <Box sx={{ display: 'flex' }}>
            <TextField
              fullWidth
              value={input}
              onChange={e => setInput(e.target.value)}
              placeholder="Type a message…"
            />
            <Button variant="contained" onClick={sendMessage}>Send</Button>
          </Box>
        </Box>
      )
    }
    """),

    # ─── DEBATE WINDOW ─────────────────────────────────────────────────
    "frontend/src/components/DebateWindow.tsx": textwrap.dedent("""
    import React from 'react'
    import { Box, Button, Typography, Paper } from '@mui/material'

    export default function DebateWindow() {
      return (
        <Box>
          <Typography variant="h6">Multi-Agent Debate</Typography>
          <Paper sx={{ p: 2, mb: 2 }}>Debate timeline will appear here…</Paper>
          <Button variant="contained">Start Debate</Button>
        </Box>
      )
    }
    """),

    # ─── AGENTS PAGE ───────────────────────────────────────────────────
    "frontend/src/pages/AgentsPage.tsx": textwrap.dedent("""
    import React, { useState } from 'react'
    import { Box, Button, CircularProgress } from '@mui/material'
    import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
    import { getAgents, createAgent, updateAgent, deleteAgent } from '../api'
    import DataTable from '../components/DataTable'
    import AgentForm from '../components/AgentForm'

    export default function AgentsPage() {
      const qc = useQueryClient()
      const { data, isLoading } = useQuery(['agents'], () => getAgents().then(r => r.data))
      const createM = useMutation(createAgent, { onSuccess: () => qc.invalidateQueries(['agents']) })
      const updateM = useMutation(({ id, data }) => updateAgent(id, data), { onSuccess: () => qc.invalidateQueries(['agents']) })
      const deleteM = useMutation(deleteAgent, { onSuccess: () => qc.invalidateQueries(['agents']) })

      const [editing, setEditing] = useState<any | null>(null)

      if (isLoading) return <CircularProgress />

      const cols = [
        { field: 'id', headerName: 'ID' },
        { field: 'name', headerName: 'Name' },
        { field: 'provider', headerName: 'Provider' },
        { field: 'enabled', headerName: 'Enabled' }
      ]

      return (
        <Box>
          <Button variant="contained" onClick={() => setEditing({})}>New Agent</Button>
          {editing && (
            <AgentForm
              initialData={editing}
              onSubmit={vals => {
                if (editing.id) updateM.mutate({ id: vals.id, data: vals })
                else createM.mutate(vals)
                setEditing(null)
              }}
            />
          )}
          <DataTable columns={cols} rows={data || []} />
        </Box>
      )
    }
    """),

    # ─── CHAT PAGE ─────────────────────────────────────────────────────
    "frontend/src/pages/ChatPage.tsx": textwrap.dedent("""
    import React, { useState } from 'react'
    import { Box, FormControl, InputLabel, Select, MenuItem } from '@mui/material'
    import { useQuery } from '@tanstack/react-query'
    import { getAgents } from '../api'
    import ChatWindow from '../components/ChatWindow'

    export default function ChatPage() {
      const { data: agents = [] } = useQuery(['agents'], () => getAgents().then(r => r.data))
      const [agentId, setAgentId] = useState(agents[0]?.id || '')

      return (
        <Box>
          <FormControl sx={{ mb: 2 }}>
            <InputLabel>Agent</InputLabel>
            <Select value={agentId} label="Agent" onChange={e => setAgentId(e.target.value)}>
              {agents.map(a => <MenuItem key={a.id} value={a.id}>{a.name}</MenuItem>)}
            </Select>
          </FormControl>
          {agentId && <ChatWindow agentId={agentId} />}
        </Box>
      )
    }
    """),

    # ─── DEBATE PAGE ───────────────────────────────────────────────────
    "frontend/src/pages/DebatePage.tsx": textwrap.dedent("""
    import React from 'react'
    import DebateWindow from '../components/DebateWindow'
    export default DebateWindow
    """),

    # ─── TASKS PAGE ───────────────────────────────────────────────────
    "frontend/src/pages/TasksPage.tsx": textwrap.dedent("""
    import React from 'react'
    export default function TasksPage() {
      return <div>Tasks & Approvals UI coming soon…</div>
    }
    """),

    # ─── MEMORY PAGE ──────────────────────────────────────────────────
    "frontend/src/pages/MemoryPage.tsx": textwrap.dedent("""
    import React from 'react'
    export default function MemoryPage() {
      return <div>Memory Browser UI coming soon…</div>
    }
    """),

    # ─── ANALYTICS PAGE ───────────────────────────────────────────────
    "frontend/src/pages/AnalyticsPage.tsx": textwrap.dedent("""
    import React from 'react'
    export default function AnalyticsPage() {
      return <div>Analytics & Logs UI coming soon…</div>
    }
    """),

    # ─── SETTINGS PAGE ────────────────────────────────────────────────
    "frontend/src/pages/SettingsPage.tsx": textwrap.dedent("""
    import React from 'react'
    export default function SettingsPage() {
      return <div>Settings UI coming soon…</div>
    }
    """),

    # ─── DOCKERFILE ───────────────────────────────────────────────────
    "docker/Dockerfile.frontend": textwrap.dedent("""
    FROM node:18-alpine
    WORKDIR /app
    COPY frontend/package.json frontend/package-lock.json* ./
    RUN npm install
    COPY frontend/ ./
    EXPOSE 3000
    CMD ["npm", "run", "dev"]
    """),
}

DOCKER_COMPOSE_PATH = Path(__file__).parent.parent / "docker" / "docker-compose.yml"
FRONTEND_SERVICE = textwrap.dedent("""
  frontend:
    build:
      context: ../
      dockerfile: docker/Dockerfile.frontend
    container_name: laborforge_frontend
    working_dir: /app
    volumes:
      - ../frontend:/app
    ports:
      - "3000:3000"
    env_file:
      - .env
    command: npm run dev
    depends_on:
      - api
""")

def main():
    root = Path(__file__).parent.parent

    # Write files
    for rel, content in FILES.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            print(f"⚠️  {rel} exists, skipping")
        else:
            dest.write_text(textwrap.dedent(content).lstrip(), encoding="utf-8")
            print(f"✅ Created {rel}")

    # Patch docker-compose.yml
    dc = DOCKER_COMPOSE_PATH
    lines = dc.read_text(encoding="utf-8").splitlines()
    if any(l.strip().startswith("frontend:") for l in lines):
        print("⚠️  frontend service already in docker-compose.yml, skipping patch")
    else:
        out = []
        for l in lines:
            out.append(l)
            if l.strip() == "services:":
                out.append(FRONTEND_SERVICE.rstrip())
        dc.write_text("\n".join(out), encoding="utf-8")
        print("✅ Patched docker-compose.yml with frontend service")

    print("\n🎉 Scaffold complete! Next steps:")
    print("  • cd frontend && npm install")
    print("  • docker-compose up --build")
    print("  • Open http://localhost:3000 for the UI")

if __name__ == "__main__":
    main()
