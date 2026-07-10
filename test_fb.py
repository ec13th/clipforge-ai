from instagrapi import Client
import json

ig_client = Client()
try:
    ig_client.load_settings("ig_session_the_hidden.layer.json")
    
    # Try to get the FB destination from various endpoints
    print("=== 1. Trying fb_search_places ===")
    try:
        res = ig_client.private_request("fb/facebook_pages_for_ig_business/")
        print(json.dumps(res, indent=2))
    except Exception as e:
        print(f"Error: {e}")

    print("\n=== 2. Trying linked_accounts ===")
    try:
        res = ig_client.private_request("linked_accounts/get_linkage_status/")
        print(json.dumps(res, indent=2))
    except Exception as e:
        print(f"Error: {e}")

    print("\n=== 3. Trying accounts_center ===")
    try:
        res = ig_client.private_request("multiple_accounts/get_account_family/")
        print(json.dumps(res, indent=2))
    except Exception as e:
        print(f"Error: {e}")

    print("\n=== 4. Trying user info with fb_page_call_to_action_id ===")
    try:
        user_info = ig_client.private_request(f"users/{ig_client.user_id}/info/")
        user = user_info.get("user", {})
        for key in user:
            if "fb" in key.lower() or "facebook" in key.lower() or "page" in key.lower():
                print(f"  {key}: {user[key]}")
    except Exception as e:
        print(f"Error: {e}")

    print("\n=== 5. Trying clip share to fb draft config ===")
    try:
        res = ig_client.private_request("clips/share_to_fb_draft_config/")
        print(json.dumps(res, indent=2))
    except Exception as e:
        print(f"Error: {e}")

    print("\n=== 6. Trying reels share to fb destinations ===")
    try:
        res = ig_client.private_request("clips/share_to_fb_destinations/")
        print(json.dumps(res, indent=2))
    except Exception as e:
        print(f"Error: {e}")

except Exception as e:
    print(f"Setup Error: {e}")
