// Проверка сборки на собственной временной SQLite и реальном локальном FastAPI.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, mkdir, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { chromium } from 'playwright'
import { preview } from 'vite'

const data = await mkdtemp(join(tmpdir(), 'itf-browser-'))
const images = resolve('../reports/ui')
const host = 'http://127.0.0.1:4173'
let backend, server, browser
async function start() {
  const child = spawn(resolve('../.venv/bin/integration-backend'), [], {
    cwd: '..',
    env: { ...process.env, ITF_CONFIGS: 'config/selfcheck.yaml', ITF_DATA_DIR: data },
  })
  backend = child
  await new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error('FastAPI не запустился за 30 с')), 30000)
    child.on('error', (e) => {
      clearTimeout(timer)
      fail(e)
    })
    child.once('exit', (code) => {
      clearTimeout(timer)
      fail(new Error('FastAPI завершился с кодом ' + code))
    })
    child.stderr.on('data', (chunk) => {
      if (String(chunk).includes('Uvicorn running on http://127.0.0.1:8080')) {
        clearTimeout(timer)
        ok()
      }
      if (String(chunk).includes('ERROR')) process.stderr.write(chunk)
    })
  })
}
async function stop() {
  if (!backend?.pid || backend.exitCode !== null || backend.signalCode !== null) return
  const exit = once(backend, 'exit')
  backend.kill('SIGTERM')
  await exit
}
try {
  await start()
  server = await preview({ logLevel: 'silent' })
  browser = await chromium.launch({ channel: process.env.ITF_BROWSER || 'chrome' })
  const p = await browser.newPage({ viewport: { width: 1440, height: 940 }, locale: 'ru-RU' })
  p.setDefaultTimeout(12000)
  const errors = []
  p.on('pageerror', (e) => errors.push(String(e)))
  const click = (name) => p.getByRole('button', { name, exact: true }).click()
  const wait = (text) => p.getByText(text, { exact: true }).first().waitFor()
  const nav = (name) => p.locator('nav').getByText(name, { exact: true }).click()
  const snap = async (name) => {
    await p.evaluate(() => document.fonts.ready)
    await p.evaluate(() => scrollTo(0, 0))
    await p.screenshot({ path: join(images, name + '.png'), fullPage: true, animations: 'disabled' })
  }
  const openRun = async (automatic = false) => {
    await click('Новый запуск')
    await p.getByLabel('Без языковой модели (offline)').check()
    if (automatic) await p.getByText('Автоматический', { exact: true }).last().click()
    else if (!streams.length) await snap('new-run')
    const [response] = await Promise.all([
      p.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/runs')),
      click('Создать запуск'),
    ])
    const created = await response.json()
    assert.equal(created.mode, automatic ? 'automatic' : 'step_by_step')
    await p.waitForURL((url) => url.pathname === '/runs/' + created.id)
    await wait('Запуск #' + created.id.slice(0, 8))
  }
  const api = async (path) => {
    const response = await p.request.get(host + '/api' + path)
    assert.equal(response.status(), 200)
    return response.json()
  }
  await mkdir(images, { recursive: true })
  assert.equal(
    (await p.request.get(host + '/api/health', { headers: { Origin: 'https://example.org' } })).status(),
    403,
  )
  assert.equal((await p.request.get(host + '/api/projects/missing')).status(), 404)
  assert.equal(
    (await p.request.post(host + '/api/projects', { data: 'x'.repeat(1020000) })).status(),
    413,
  )
  const schema = await (await p.request.get('http://127.0.0.1:8080/openapi.json')).json()
  const file = JSON.parse(await readFile('public/selfcheck.json', 'utf8'))
  assert.deepEqual(file, {
    openapi: schema.openapi,
    info: schema.info,
    paths: { '/api/health': schema.paths['/api/health'] },
  })
  await p.goto(host)
  await wait('Начните с первого проекта')
  await snap('start')
  await click('Создать проект')
  const name = p.getByLabel('Название проекта')
  await name.fill('Самопроверка')
  await p.locator('select[name=environment]').selectOption('selfcheck')
  await click('Создать')
  await click('Изменить')
  await name.fill('Самопроверка платформы')
  await click('Сохранить')
  await p.getByRole('heading', { name: 'Самопроверка платформы' }).waitFor()
  const project = p.url()
  const upload = p.locator('input[type=file]')
  await upload.setInputFiles({
    name: 'invalid.yaml',
    mimeType: 'application/yaml',
    buffer: Buffer.from('openapi: ['),
  })
  await p.getByRole('alert').filter({ hasText: '422' }).waitFor()
  await snap('validation')
  await upload.setInputFiles('public/selfcheck.json')
  await wait('selfcheck.json')
  await snap('project')
  console.log('Проект, окружение, переименование, загрузка, 403/404/413/422 ✓')
  // Прерываем первое подключение, не подменяя ответы FastAPI.
  const streams = []
  await p.route('**/events?stream=true*', async (route) => {
    streams.push(new URL(route.request().url()).searchParams.get('after'))
    if (streams.length === 1) await route.abort()
    else await route.continue()
  })
  await openRun()
  await wait('Подтвердить планирование')
  await wait('Опрос по HTTP')
  await p.locator('.log tbody tr').nth(3).waitFor()
  await wait('SSE подключён')
  assert.ok(Number(streams.at(-1)) >= 4)
  await p.getByLabel('Достоверность').selectOption('VERIFIED')
  await p.getByPlaceholder('Поиск по тексту, пути или ID').fill('/api/health')
  await p.locator('td .badge.VERIFIED').first().waitFor()
  await snap('requirements')
  await click('Исходный JSON')
  const analysis = JSON.parse(await p.locator('pre').first().innerText())
  assert.ok(analysis.requirements.some((r) => r.status === 'VERIFIED'))
  await click('Вернуться к анализу')
  const runPage = p.url()
  const key = '/runs/' + new URL(runPage).pathname.split('/').pop()
  await click('Подтвердить планирование')
  await wait('Подтвердить выполнение')
  const plan = await api(key + '/scenarios')
  assert.equal(plan.eligible_ids.length, 1)
  const allowed = plan.scenarios.find((s) => s.id === plan.eligible_ids[0])
  assert.equal(allowed.steps.length, 1)
  assert.equal(allowed.steps[0].method, 'GET')
  assert.equal(allowed.steps[0].path, '/api/health')
  await p.getByLabel('Доступность', { exact: true }).selectOption('available')
  await p.getByPlaceholder('Найти сценарий').fill('/api/health')
  await p.getByLabel(/Выбрать доступные в списке/).check()
  const remember = p.getByLabel(/Запомнить разрешение/)
  assert.equal(await remember.isChecked(), false)
  await p.locator('.case summary').click()
  await snap('plan')
  await click('Подтвердить выполнение')
  await wait('Открыть отчёт')
  await wait('PASSED')
  await p.locator('.expand summary').click()
  await snap('run')
  await p.getByRole('button', { name: /События/ }).click()
  await wait('Обработка завершена')
  const log = await api(key + '/events')
  const rendered = await p.locator('.log tbody tr td:first-child').allTextContents()
  assert.deepEqual(
    rendered.map(Number),
    log.map((e) => e.sequence),
  )
  assert.equal(new Set(rendered).size, log.length)
  await snap('events')
  console.log('Пошаговый запуск и восстановление SSE ✓', streams, log.length, 'событий')
  await nav('Агенты')
  await wait('Журнал сохранён')
  await p.locator('.log tbody tr').first().waitFor()
  await snap('agents')
  await nav('Целостность данных')
  await wait('Нет результатов SQL-проверок')
  await snap('integrity')
  await nav('Отчёты')
  await p.locator('.chart-ring svg').waitFor()
  await snap('report')
  const tab = (text) => p.locator('.tabs').getByText(text, { exact: true }).click()
  await tab('Диагностика')
  await wait('Диагностических выводов нет')
  await tab('Markdown')
  await p.locator('.markdown pre').first().waitFor()
  await snap('markdown')
  await tab('JSON')
  const report = JSON.parse(await p.locator('pre').first().innerText())
  assert.deepEqual(report, await api(key + '/reports'))
  assert.equal(report.counts.PASSED, 1)
  for (const [label, format] of [
    ['JSON', 'json'],
    ['Markdown', 'markdown'],
    ['JUnit XML', 'junit'],
  ]) {
    const [file] = await Promise.all([
      p.waitForEvent('download'),
      p.locator('.heading').getByRole('button', { name: label }).click(),
    ])
    const original = await p.request.get(host + '/api' + key + '/reports?format=' + format)
    assert.deepEqual(await readFile(await file.path()), await original.body())
  }
  console.log(
    'Диагностика, Markdown, JSON, три загрузки побайтно совпали с API ✓',
    report.coverage_percent + '%',
  )
  await nav('Обзор')
  await p.locator('.chart-ring svg').waitFor()
  await snap('overview')
  await p.setViewportSize({ width: 390, height: 844 })
  for (const path of [
    '/',
    '/projects',
    '/requirements',
    '/scenarios',
    '/runs',
    '/integrity',
    '/agents',
    '/reports',
  ]) {
    await p.goto(host + path)
    await p.locator('h1').first().waitFor()
    if (path === '/reports' || path === '/') await p.locator('.chart-ring svg').waitFor()
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 390, path)
    if (path === '/reports') await snap('mobile-reports')
  }
  await p.setViewportSize({ width: 1440, height: 940 })
  await stop()
  await p.goto(project)
  await wait('Не удалось загрузить данные')
  await snap('unavailable')
  await start()
  await click('Повторить')
  await p.locator('a[href*="' + key + '"]').click()
  await wait('PASSED')
  assert.deepEqual(await api(key + '/reports'), report)
  console.log('Узкий экран, недоступность FastAPI, перезапуск, сохранённая история ✓')
  // Без запомненного разрешения автоматический запуск не должен выполнить HTTP-шаг.
  await openRun(true)
  await wait('Открыть отчёт')
  await wait('SKIPPED')
  await openRun()
  await wait('Подтвердить планирование')
  // Конкурирующее подтверждение другой сессии, затем исходный POST из браузера.
  let requests = 0
  await p.route('**/approve', async (route) => {
    requests++
    const response = await p.request.post(route.request().url(), { data: { stage: 'PLANNING' } })
    assert.equal(response.status(), 202)
    await route.continue()
  })
  await click('Подтвердить планирование')
  await p.getByRole('alert').filter({ hasText: '409' }).waitFor()
  await wait('Подтвердить выполнение')
  await snap('conflict')
  await click('Отменить запуск')
  await click('Подтвердить отмену')
  await wait('Отменён')
  assert.equal(requests, 1)
  await p.unroute('**/approve')
  await openRun()
  await click('Подтвердить планирование')
  await p.getByLabel(/Выбрать доступные в списке/).check()
  await remember.check()
  await click('Подтвердить выполнение')
  await wait('PASSED')
  await openRun(true)
  await wait('PASSED')
  const automatic = await api(new URL(p.url()).pathname)
  assert.equal(automatic.mode, 'automatic')
  assert.deepEqual(automatic.approved, plan.eligible_ids)
  console.log('Автоматический запуск с сохранённым разрешением ✓')
  assert.deepEqual(errors, [])
  console.log('Автоматический запуск без разрешения, 409 без повтора POST, отмена ✓')
} finally {
  await browser?.close()
  await server?.close()
  await stop()
  await rm(data, { recursive: true, force: true })
}
