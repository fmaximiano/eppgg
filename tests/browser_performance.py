"""Requests, progress feedback and recovery during scenario changes."""
import json
import os
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


def check_scenarios(page):
    requests = []
    page.on('request', lambda req: requests.append(urlparse(req.url).path))
    page.goto(os.getenv('APP_URL', 'http://127.0.0.1:8000'))
    save = page.locator('#save')
    status = page.locator('#activity')
    compare = page.locator('#run-compare')
    expect(save).to_be_enabled()
    save.click()
    expect(page.locator('#toast')).to_contain_text('Cenário salvo')
    page.locator('[name=name]').fill('Outra simulação')
    save.click()
    expect(page.locator('#saved-count')).to_have_text('2')
    saved = page.evaluate("JSON.parse(localStorage.getItem('eppgg.scenarios.v1'))")
    assert [s['name'] for s in saved] == ['Minha simulação', 'Outra simulação']
    assert requests.count('/api/calculate') == 1

    with page.expect_download() as download:
        page.locator('[data-format=json]').click()
    assert json.loads(download.value.path().read_text()) == page.evaluate('lastResult')
    assert '/api/export/json' not in requests
    page.locator('[data-tab=compare]').click()
    page.locator('.load-scenario').first.click()
    expect(save).to_be_enabled()
    assert requests.count('/api/parameters') == 1
    assert requests.count('/api/calculate') == 2

    # Hold real requests until the UI has acknowledged them.
    pending = []
    page.route('**/api/calculate', lambda route: pending.append(route))
    with page.expect_request('**/api/calculate'):
        page.locator('[name=adi]').fill('84')
    expect(status).to_have_text('Calculando salário…')
    expect(save).to_be_disabled()
    expect(page.locator('#result')).to_have_attribute('aria-busy', 'true')
    pending.pop().continue_()
    expect(save).to_be_enabled()
    expect(status).to_be_hidden()
    page.evaluate('''() => {
        window.setItem = Storage.prototype.setItem;
        Storage.prototype.setItem = () => { throw new DOMException('QuotaExceededError') };
    }''')
    save.click()
    expect(page.locator('#toast')).to_contain_text('não permitiu gravar')
    assert page.evaluate('saved') == saved
    page.evaluate('() => { Storage.prototype.setItem = window.setItem }')

    page.locator('[data-tab=compare]').click()
    page.route('**/api/compare', lambda route: pending.append(route))
    with page.expect_request('**/api/compare'):
        compare.click()
    expect(status).to_be_visible()
    expect(status).to_have_text('Comparando cenários…')
    expect(compare).to_be_disabled()
    compare.evaluate('button => button.click()')
    assert requests.count('/api/compare') == 1
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if os.getenv('SCREENSHOTS_DIR'):
        page.screenshot(path=os.path.join(os.environ['SCREENSHOTS_DIR'], f"compare-{page.viewport_size['width']}.png"))
    pending.pop().abort()
    expect(page.locator('#comparison-result [role=alert]')).to_be_visible()
    expect(status).to_be_hidden()
    expect(compare).to_be_enabled()
    with page.expect_request('**/api/compare'):
        compare.click()
    expect(status).to_be_visible()
    page.locator('.delete-scenario').first.click()
    pending.pop().continue_()
    expect(status).to_be_hidden()
    expect(page.locator('#comparison-result')).to_be_empty()


if __name__ == '__main__':
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
                                    args=['--no-sandbox'])
        for width in (1440, 390):
            page = browser.new_page(viewport={'width': width, 'height': 844},
                                    reduced_motion='reduce' if width == 390 else 'no-preference')
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            check_scenarios(page)
            assert not errors, errors
            page.close()
            print(f'PASS: cenários, requisições e carregamento {width}px')
        browser.close()
