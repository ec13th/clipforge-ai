from playwright.sync_api import sync_playwright
import time

def login_instagram():
    print("Launching visible browser...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        
        print("Navigating to Instagram...")
        page.goto("https://www.instagram.com/")
        
        print("===================================================")
        print("Browser is open! Please manually log into mrbe_ast3211")
        print("and resolve any security challenges on screen.")
        print("The browser will stay open for 5 minutes...")
        print("===================================================")
        
        # Keep the browser open for 5 minutes
        time.sleep(300)
        
        print("Closing browser.")
        browser.close()

if __name__ == "__main__":
    login_instagram()
