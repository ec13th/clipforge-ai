import requests
import time
import sys

BASE_URL = "http://localhost:5000"

def run_test():
    print("1. Starting processing job...")
    data = {
        "youtube_url": "https://www.youtube.com/watch?v=uk6H-ryc1Wg", # Dr Israr Ahmed short lecture
        "num_clips": "1",
        "min_duration": "30",
        "max_duration": "60",
        "crop_vertical": "true",
        "captions": "true"
    }
    try:
        resp = requests.post(f"{BASE_URL}/api/process", data=data)
        resp.raise_for_status()
        job_id = resp.json().get("job_id")
        print(f"Job ID: {job_id}")
    except Exception as e:
        print(f"Failed to start job: {e}")
        sys.exit(1)

    print("2. Polling for job completion...")
    clips = []
    while True:
        time.sleep(2)
        try:
            r = requests.get(f"{BASE_URL}/api/status/{job_id}")
            status_data = r.json()
            status = status_data.get("status")
            progress = status_data.get("progress")
            msg = status_data.get("message")
            print(f"Status: {status} | Progress: {progress}% | Msg: {msg}")

            if status == "done":
                clips = status_data.get("clips", [])
                break
            elif status == "error":
                print(f"Job failed with error: {msg}")
                sys.exit(1)
        except Exception as e:
            print(f"Polling error: {e}")
            sys.exit(1)

    if not clips:
        print("No clips generated!")
        sys.exit(1)

    print(f"Generated {len(clips)} clips!")
    target_clip = clips[0]
    filename = target_clip.get("filename")
    print(f"Target Clip: {filename}")

    # Now let's schedule it
    print("3. Scheduling for Instagram upload (1 minute from now)...")
    from datetime import datetime, timedelta
    schedule_time = (datetime.now() + timedelta(minutes=1)).isoformat()[:16]
    
    sched_data = {
        "filename": filename,
        "platforms": ["instagram"],
        "caption": "Golden words by Dr Israr Ahmed ❤️\n\n#islam #drisrarahmed #quran #islamicreminder #deen",
        "schedule_time": schedule_time
    }
    
    try:
        r = requests.post(f"{BASE_URL}/api/schedule", json=sched_data)
        r.raise_for_status()
        print(f"Schedule Response: {r.json()}")
    except Exception as e:
        print(f"Failed to schedule: {e}")
        sys.exit(1)

    print("Test workflow completed successfully! Waiting for scheduler to trigger...")

if __name__ == "__main__":
    run_test()
