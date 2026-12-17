import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const here = fileURLToPath(new URL('.', import.meta.url))
const runtimeFile = path.resolve(here, '../api/data/runtime.json')

function readRuntime() {
  try {
    return JSON.parse(fs.readFileSync(runtimeFile, 'utf-8'))
  } catch {
    return {}
  }
}

function updateRuntime(patch) {
  try {
    const data = { ...readRuntime(), ...patch }
    fs.mkdirSync(path.dirname(runtimeFile), { recursive: true })
    fs.writeFileSync(runtimeFile, JSON.stringify(data, null, 2))
  } catch {
    /* runtime file is best-effort */
  }
}

const env = process.env
const apiPort = Number(env.HAOYUAN_API_PORT || readRuntime().api_port) || 8030
const webPort = Number(env.HAOYUAN_WEB_PORT || readRuntime().web_port_config) || 8130
const apiTarget = `http://127.0.0.1:${apiPort}`
const noOpen = ["1", "true", "yes", "on"].includes(String(env.HAOYUAN_NO_OPEN || "").toLowerCase())

const runtimePortWriter = {
  name: 'haoyuan-runtime-port',
  configureServer(server) {
    if (!server.httpServer) return
    server.httpServer.once('listening', () => {
      const address = server.httpServer.address()
      if (address && typeof address === 'object' && address.port) {
        updateRuntime({ web_port: address.port })
      }
    })
  }
}

const swBuildStamp = {
  name: 'haoyuan-sw-build-stamp',
  // Stamp dist/sw.js with a unique id on every build so each deploy ships a new
  // service worker. The browser then updates it and open tabs reload onto the
  // new build instead of referencing content-hashed chunks a clean build removed.
  closeBundle() {
    try {
      const sw = path.resolve(here, 'dist', 'sw.js')
      if (!fs.existsSync(sw)) return
      const body = fs.readFileSync(sw, 'utf-8').replace(/__HY_BUILD__/g, String(Date.now()))
      fs.writeFileSync(sw, body)
    } catch {
      /* build stamp is best-effort */
    }
  }
}

export default defineConfig({
  plugins: [vue(), runtimePortWriter, swBuildStamp],
  server: {
    port: webPort,
    strictPort: false,
    // Open the browser on the actual (possibly auto-incremented) port so
    // `dev.bat` / `npm run dev` lands on the product page automatically.
    // Set HAOYUAN_NO_OPEN=1 to disable (e.g. headless/CI).
    open: !noOpen,
    watch: {
      // Build output is not source: watching it made Vite rescan hundreds of
      // stale hashed chunks and reload the page whenever a build rewrote dist.
      ignored: ['**/dist/**', '**/.haoyuan-web*.log']
    },
    proxy: {
      '/api': { target: apiTarget, changeOrigin: true },
      '/docs': { target: apiTarget, changeOrigin: true },
      '/ws': { target: `ws://127.0.0.1:${apiPort}`, ws: true }
    }
  },
  preview: {
    port: webPort,
    strictPort: false
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    // Clear stale hashed chunks on every build; keeping them made dist grow to
    // hundreds of megabytes. The service worker is re-stamped with a new build
    // id each build, and the web client self-recovers from chunk load errors.
    emptyOutDir: true
  }
})
