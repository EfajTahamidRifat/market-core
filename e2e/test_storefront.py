"""Browser journeys through the storefront and admin."""

from __future__ import annotations

import os
import re

from playwright.sync_api import Page, expect

from e2e.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, mark_verified, new_email

PASSWORD = "a long test passphrase"


def register(page: Page, base_url: str) -> str:
    email = new_email()
    page.goto(f"{base_url}/register")
    page.get_by_label("Full name").fill("Ada Buyer")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_test_id("register-submit").click()
    expect(page.get_by_test_id("account-heading")).to_contain_text("Hello, Ada")
    return email


def add_first_in_stock(page: Page, base_url: str, slug: str = "merino-crewneck") -> None:
    page.goto(f"{base_url}/products/{slug}")
    page.get_by_role("radio", name="size M").check(force=True)
    expect(page.get_by_test_id("add-to-bag")).to_have_text("Add to bag")
    page.get_by_test_id("add-to-bag").click()
    expect(page).to_have_url(re.compile(r"/bag$"))


def test_home_and_listing(page: Page, base_url: str, shot, csp_errors):
    page.goto(base_url + "/")
    expect(page.locator(".hero")).to_be_visible()
    shot("01-home")
    page.goto(base_url + "/shop")
    expect(page.get_by_test_id("product-card").first).to_be_visible()
    assert page.get_by_test_id("product-card").count() >= 6
    shot("02-shop")
    page.goto(base_url + "/shop/outerwear")
    expect(page.get_by_test_id("product-card").first).to_be_visible()
    assert csp_errors == []


def test_product_page_and_bag(page: Page, base_url: str, shot, csp_errors):
    page.goto(base_url + "/shop")
    page.get_by_test_id("product-card").first.click()
    expect(page.locator(".buybox h1")).to_be_visible()
    expect(page.locator("#option-groups .swatch").first).to_be_visible()
    shot("03-product")
    add_first_in_stock(page, base_url)
    expect(page.get_by_test_id("bag-line")).to_have_count(1)
    expect(page.get_by_test_id("cart-count")).to_have_text("1")
    shot("04-bag")
    assert csp_errors == []


def test_checkout_with_test_payment(page: Page, base_url: str, shot, csp_errors):
    email = register(page, base_url)
    mark_verified(email)
    add_first_in_stock(page, base_url)
    page.get_by_test_id("go-checkout").click()
    page.get_by_role("link", name="Add one").click()
    page.get_by_label("Address line 1").fill("1 Market Street")
    page.get_by_label("City").fill("Austin")
    page.get_by_label("State or region").fill("TX")
    page.get_by_label("Postcode").fill("78701")
    page.get_by_label("Country code (e.g. US)").fill("US")
    page.get_by_test_id("address-submit").click()
    expect(page).to_have_url(re.compile(r"/checkout$"))
    expect(page.get_by_test_id("checkout-total")).to_be_visible()
    shot("05-checkout")
    page.get_by_test_id("place-order").click()
    expect(page).to_have_url(re.compile(r"/checkout/pay/"))
    shot("06-payment")
    page.get_by_test_id("simulate-pay").click()
    expect(page.get_by_test_id("thank-you")).to_be_visible()
    shot("07-order-complete")
    page.goto(base_url + "/account/orders")
    expect(page.locator("table tbody tr")).to_have_count(1)
    shot("08-account-orders")
    assert csp_errors == []


def test_admin_dashboard_and_order(page: Page, base_url: str, shot, csp_errors):
    page.goto(base_url + "/login")
    page.get_by_label("Email").fill(ADMIN_EMAIL)
    page.get_by_label("Password").fill(ADMIN_PASSWORD)
    page.get_by_test_id("login-submit").click()
    expect(page).to_have_url(re.compile(r"/admin/$"))
    expect(page.get_by_test_id("kpi-revenue")).to_be_visible()
    shot("09-admin-dashboard")
    page.goto(base_url + "/admin/products")
    expect(page.locator("table tbody tr").first).to_be_visible()
    shot("10-admin-products")
    page.locator("table tbody tr a").first.click()
    shot("11-admin-product-edit")
    page.goto(base_url + "/admin/orders?status=paid")
    rows = page.locator("table tbody tr a")
    if rows.count():
        rows.first.click()
        page.get_by_test_id("mark-processing").click()
        expect(page.locator(".admin-top .badge")).to_have_text("Processing")
        shot("12-admin-order")
    assert csp_errors == []


def test_mobile_and_reduced_motion(browser, base_url: str):
    context = browser.new_context(
        viewport={"width": 390, "height": 844}, reduced_motion="reduce", is_mobile=True
    )
    page = context.new_page()
    page.goto(base_url + "/")
    page.get_by_role("button", name="Menu").click()
    expect(page.locator("#drawer")).to_have_class(re.compile("is-open"))
    page.locator("[data-drawer-close]").click()
    page.goto(base_url + "/shop")
    # With reduced motion nothing waits on scroll animations to become visible.
    expect(page.get_by_test_id("product-card").first).to_be_visible()
    shots = os.environ.get("E2E_SCREENSHOTS")
    if shots:
        page.wait_for_timeout(500)
        page.screenshot(path=f"{shots}/13-mobile-shop.png", full_page=True)
    context.close()
