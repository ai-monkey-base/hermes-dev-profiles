import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

const { chromium } = await import(pathToFileURL(process.env.P0_PLAYWRIGHT).href)
const { url, cards, candidate, workspace, handoff } = JSON.parse(await readStdin())
const browser = await chromium.launch({ executablePath: process.env.P0_CHROMIUM })
const page = await browser.newPage({ locale: 'en-US' })
const origin = new URL(url).origin
const requests = []

async function readStdin() {
  const chunks = []
  for await (const chunk of process.stdin) chunks.push(chunk)
  return Buffer.concat(chunks).toString()
}

try {
  await page.route('**/*', route =>
    new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
  page.on('response', response => {
    const path = new URL(response.url()).pathname
    if (path.startsWith('/api/')) requests.push([path, response.status()])
  })
  await page.addInitScript(() => {
    localStorage.setItem('hermes.desktop.pluginDecisions.v2', JSON.stringify({ kanban: true }))
  })
  await page.goto(url)
  await page.getByText('Kanban', { exact: true }).click()

  async function openCard(title) {
    await page.getByText(title, { exact: true }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('heading', { name: title }).waitFor()
    return dialog
  }

  async function approve(key) {
    const card = cards[key]
    const dialog = await openCard(card.title)
    await dialog.getByText(candidate[key], { exact: true }).waitFor()
    await dialog.getByText(workspace, { exact: true }).first().waitFor()
    assert.ok((await dialog.getByText(String(handoff[key]), { exact: true }).count()) > 0)
    const button = dialog.getByRole('button', { name: 'Approve candidate' })
    assert.ok(await button.isDisabled())
    await dialog.getByLabel('Review evidence').fill('Operator inspected the displayed checkout and candidate.')
    const [post] = await Promise.all([
      page.waitForResponse(response => response.url().includes(`/tasks/${card.id}/candidate-approval`)),
      button.click()
    ])
    assert.equal(post.status(), 200, await post.text())
    const receipt = await post.json()
    assert.equal(receipt.candidate_id, candidate[key])
    assert.equal(receipt.task_id, card.id)
    await dialog.getByRole('button', { name: 'Done', exact: true }).waitFor()
    await page.keyboard.press('Escape')
  }

  await approve('valid')
  const plain = await openCard(cards.plain.title)
  await plain.getByRole('button', { name: 'Review', exact: true }).click()
  const [move] = await Promise.all([
    page.waitForResponse(response => response.request().method() === 'PATCH' &&
      response.url().includes(`/tasks/${cards.plain.id}`)),
    page.getByRole('menuitem', { name: 'Done', exact: true }).click()
  ])
  assert.equal(move.status(), 200, await move.text())
  await plain.getByRole('button', { name: 'Done', exact: true }).waitFor()
  await page.keyboard.press('Escape')
  await approve('stale')
  console.log('Browser: two explicit candidate approvals and one ordinary move to Done reached Kanban.')
} catch (error) {
  const body = await page.locator('body').innerText({ timeout: 1000 }).catch(() => '')
  console.error(JSON.stringify({ location: new URL(page.url()).pathname, body: body.slice(0, 900),
    requests: requests.slice(-16) }))
  await page.screenshot({ path: 'webapp-failure.png' }).catch(() => {})
  throw new Error(String(error).replaceAll(url, '<private Webapp launch URL>'))
} finally {
  await browser.close()
}
