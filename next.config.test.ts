import { afterEach, describe, expect, it, vi } from 'vitest'

async function loadConfig(basePath?: string) {
  vi.resetModules()
  if (basePath === undefined) {
    delete process.env.NEXT_PUBLIC_BASE_PATH
  } else {
    process.env.NEXT_PUBLIC_BASE_PATH = basePath
  }
  const mod = await import('./next.config.mjs')
  return mod.default
}

afterEach(() => {
  delete process.env.NEXT_PUBLIC_BASE_PATH
})

describe('next.config', () => {
  it('test_next_config_uses_env_base_path', async () => {
    const config = await loadConfig()

    expect(config.basePath).toBe('')
    expect(config.assetPrefix).toBe('')
    expect(config.env.NEXT_PUBLIC_BASE_PATH).toBe('')
  })

  it('test_next_config_accepts_custom_base_path', async () => {
    const config = await loadConfig('/prefijo')

    expect(config.basePath).toBe('/prefijo')
    expect(config.assetPrefix).toBe('/prefijo')
    expect(config.env.NEXT_PUBLIC_BASE_PATH).toBe('/prefijo')
  })

  it('test_next_config_normalizes_trailing_slash', async () => {
    const config = await loadConfig('/prefijo/')

    expect(config.basePath).toBe('/prefijo')
    expect(config.assetPrefix).toBe('/prefijo')
  })

  it('test_next_config_keeps_static_export', async () => {
    const config = await loadConfig()

    expect(config.output).toBe('export')
    expect(config.trailingSlash).toBe(true)
    expect(config.images.unoptimized).toBe(true)
  })
})
