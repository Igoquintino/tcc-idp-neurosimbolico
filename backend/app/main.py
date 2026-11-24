export OPENROUTER_API_KEY=sk-or-v1-...

import requests
import base64
import json

with open("image.png", "rb") as f:
  image_base64 = base64.b64encode(f.read()).decode("utf-8")

# The model answers narrow, typed questions about the state. Your code owns the workflow.
response = requests.post(
  url="https://openrouter.ai/api/alpha/decisions",
  headers={
    "Authorization": "Bearer <OPENROUTER_API_KEY>",
    "Content-Type": "application/json",
    "HTTP-Referer": "<YOUR_SITE_URL>", # Optional. Site URL for rankings on openrouter.ai.
    "X-OpenRouter-Title": "<YOUR_SITE_NAME>", # Optional. Site title for rankings on openrouter.ai.
  },
  data=json.dumps({
    "model": "typesafe/jev-1.14",
    "state": [
      "Listing: vintage red bicycle, light scratches on the frame",
      {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_base64}"}}
    ],
    "questions": {
      "matches_listing": {
        "type": "noul",
        "instructions": "Does the attached media show the listed item?",
        "criteria": {
          "true": "The listed item is shown",
          "false": "Something else or nothing is shown"
        }
      },
      "category": {
        "type": "choice",
        "instructions": "Which category fits this listing?",
        "criteria": {
          "bikes": "Complete bicycles",
          "parts": "Components and accessories",
          "apparel": "Clothing and gear"
        }
      },
      "condition": {
        "type": "score",
        "instructions": "How worn is the item?",
        "criteria": ["Like new", "Light wear", "Heavy wear"]
      }
    }
  })
)

answers = response.json()["answers"]
# noul is a probability from 0 (no) to 1 (yes); choice and score carry the full distribution.
print(answers["matches_listing"]["noul"])
print(answers["category"]["choice"], answers["category"]["probabilities"])
print(answers["condition"]["score"])

if answers["matches_listing"]["noul"] > 0.8 and answers["category"]["choice"] == "bikes":
  pass  # publish_listing(...)