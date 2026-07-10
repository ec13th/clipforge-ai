import traceback
from instagrapi import Client

try:
    cl = Client()
    cl.login('the_hidden.layer', '14321432')
    print("Logged in successfully!")
    cl.clip_upload(r'D:\CLIP FORGE\outputs\clip_ae9b9800_1.mp4', 'Test')
    print("Upload successful!")
except Exception as e:
    print('ERROR:', repr(e))
    traceback.print_exc()
