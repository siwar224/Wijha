<p align="center">
  <img src="docs/logo.png" alt="Wijha logo" width="180">
</p>

<h1 align="center">Wijha</h1>

<p align="center">
  Turns a travel request written in everyday French, Arabic or English into a checked, structured trip brief.
</p>

![Wijha home page in English, with a message box and example trips](docs/home.png)

Travel customers rarely fill in every field of a form. They write "Rome in April with my two kids, flying from Tunis" and leave out the budget, the length of the stay and the children's ages.

Wijha (وجهة, Arabic for "destination") reads that message, keeps what the customer said, and asks for the rest in the customer's own language. Once nothing is missing, it shows a summary for the customer to check and confirm. After that, the customer can search for flights that match the trip.

The flights are test offers from [Duffel](https://duffel.com), so the flights and prices are not real. Wijha does not search for hotels and cannot book anything.

## Features

- **Three languages.** The web page and the questions are available in French, Arabic and English, with a right-to-left layout for Arabic.
- **Only what the customer said.** The model is told to use only the customer's words and to leave everything else empty. There is one exception: "dinars", "dirhams" or "riyals" alone can mean several currencies, so Wijha uses the country the customer leaves from (TND from Tunisia, MAD from Morocco, SAR from Saudi Arabia) and asks in every other case.
- **Voice messages.** Customers can speak instead of typing. The recording becomes text that they check before sending.
- **Relevant questions.** Wijha asks only for missing details, at most two questions at a time.
- **Flight search.** Once the trip is confirmed, Wijha shows up to three of the cheapest test offers, and says when one costs more than the budget.
- **Hosted or local model.** One setting switches between a model on Groq and a model running on your own computer.
- **No stored conversations.** The server keeps nothing between requests and never logs message text. With the hosted model, messages are sent to Groq. Voice recordings always go to Groq to be turned into text. A flight search sends Duffel the cities, dates, number of travellers and children's ages, but never the messages.

## How it works

```mermaid
flowchart TD
    A[Customer's messages] --> B[Language model fills in the brief]
    B --> C{Does the brief<br>follow the rules?}
    C -- "No: one more try" --> B
    C -- Yes --> D[Python code lists what is missing]
    D -- Something is missing --> E[Question in the customer's language]
    E --> A
    D -- Nothing is missing --> F[Summary to confirm]
    F --> G[Flight search with test offers]
```

The language model has one job: turning free text into fields. Everything that can be decided by a fixed rule is ordinary Python code:

| Step | Done by | File |
| --- | --- | --- |
| Read the messages and fill in the fields | Language model | `app/trips/prompts/extract_v1.txt` |
| Check types, limits and dates | Pydantic | `app/trips/schemas.py` |
| Retry after a failure | Python | `app/llm/retries.py`, `app/trips/extractor.py` |
| List the missing details | Python | `app/trips/completeness.py` |
| Write the next question | Fixed sentences | `app/trips/questions.py` |
| Search for flights and choose the offers | Duffel and Python | `app/trips/flights/` |

As a result, the same brief always leads to the same question, and these steps can be tested without calling a model.

### When something goes wrong

| Problem | What Wijha does |
| --- | --- |
| The model is slow or unavailable | Stops waiting after 20 seconds by default, then retries up to twice with a growing delay |
| The rate limit is reached | Waits for the time the provider gives, or gives up at once if that is over 20 seconds |
| The answer breaks a rule | Asks the model once more and says which rule was broken, then returns an error |
| A message is empty or over 2,000 characters | Refuses it before calling the model |

## Getting started

You need Python 3.11 or newer, and either a [Groq API key](https://console.groq.com/keys) or a local model.

**1. Get the code**

```bash
git clone https://github.com/siwar224/Wijha.git
cd Wijha
python -m venv .venv
```

**2. Activate the virtual environment**

On Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
```

On macOS or Linux:

```bash
source .venv/bin/activate
```

**3. Install the dependencies**

```bash
python -m pip install --upgrade pip
python -m pip install -e . --group dev
```

**4. Create your settings file**

```bash
cp .env.example .env
```

Open `.env` and add your key after `GROQ_API_KEY=`. Git ignores this file, so the key stays on your computer.

The flight search is optional. To use it, create a test token in Duffel's dashboard and add it after `DUFFEL_TOKEN=`. Wijha refuses live tokens.

**5. Start the app**

```bash
python -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000> to use the page, or <http://127.0.0.1:8000/docs> to explore the API.

### Running with Docker

With [Docker](https://docs.docker.com/get-started/get-docker/), you don't need Python. Get the code and create `.env` as in steps 1 and 4, without quotes around the values, then build the image:

```bash
docker build --tag wijha .
```

Start the app, then open <http://127.0.0.1:8000>:

```bash
docker run --rm --name wijha --env-file .env --publish 127.0.0.1:8000:8000 wijha
```

The keys are read from `.env` when the container starts. They are never part of the image. To stop the app, run `docker stop wijha` in another terminal.

The container's clock uses UTC. To make "today" and "tomorrow" follow your own time zone, add for example `--env TZ=Europe/Paris` before `--publish`.

### Using a local model

Wijha can also use a model served by `llama-server`, which is part of [llama.cpp](https://github.com/ggml-org/llama.cpp):

```bash
llama-server -m path/to/model.gguf --port 8080
```

Then set `LLM_PROVIDER=local` in `.env` and restart the app. Typed messages then need no API key. Voice messages still need the Groq key.

If Wijha runs in Docker Desktop and the model runs on the same computer, also set `LOCAL_BASE_URL=http://host.docker.internal:8080/v1`. Inside a container, `127.0.0.1` means the container itself.

### Settings

| Name | Default | Purpose |
| --- | --- | --- |
| `LLM_PROVIDER` | `hosted` | `hosted` for Groq, `local` for llama.cpp |
| `GROQ_API_KEY` | none | Required for the hosted model and for voice messages |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Model used on Groq |
| `GROQ_REASONING_EFFORT` | `none` | How much the hosted model thinks before it answers |
| `GROQ_WHISPER_MODEL` | `whisper-large-v3` | Model that turns voice messages into text |
| `LOCAL_BASE_URL` | `http://127.0.0.1:8080/v1` | Address of the local model server |
| `LOCAL_MODEL` | `qwen2.5-1.5b` | Name of the local model |
| `CLOUDFLARE_ACCOUNT_ID` | none | Needed to turn documents into vectors (not used by the app yet) |
| `CLOUDFLARE_API_TOKEN` | none | Key for the same service, Cloudflare Workers AI |
| `DUFFEL_TOKEN` | none | Required for the flight search. Must start with `duffel_test_` |
| `LLM_TIMEOUT_SECONDS` | `20` | How long to wait for a model |

## API

### `POST /trip-requests`

The server keeps nothing between requests, so each request contains the whole conversation, oldest message first. `role` is `customer` for the customer's messages and `app` for Wijha's questions.

```json
{
  "messages": [
    {"role": "customer", "text": "Rome in April with my two kids, flying from Tunis"}
  ]
}
```

Example response, for a request sent in December 2026:

```json
{
  "status": "needs_info",
  "brief": {
    "destination": "Rome",
    "departure_city": "Tunis",
    "start_date": null,
    "end_date": null,
    "travel_month": "2027-04",
    "nights": null,
    "one_way": false,
    "adults": null,
    "children_mentioned": true,
    "children": 2,
    "child_ages": [],
    "budget_amount": null,
    "budget_currency": null,
    "constraints": [],
    "language": "en"
  },
  "missing": [
    "nights",
    "adults",
    "child_ages",
    "budget_amount",
    "budget_currency"
  ],
  "question": "How many nights would you like to stay, or is it a one-way trip? How many adults are travelling?"
}
```

`status` is `needs_info` while details are missing and `complete` when the brief is ready. `question` is `null` once the brief is complete.

A brief is complete when it has:

- a destination and a departure city
- a start date or a travel month
- an end date, a number of nights, or a clear statement that the trip is one way
- the number of adults
- the number of children and their ages, if the customer mentions children
- a total budget in EUR, TND, MAD, SAR or USD

| Error | Meaning |
| --- | --- |
| `422` | The request is not valid, for example an empty message |
| `500` | The Groq API key is missing |
| `502` | The model is unavailable, or its answer was invalid twice |
| `503` | The rate limit is reached |
| `504` | The model took too long |

### `POST /transcriptions`

Turns a voice recording into text. The request body is the recording itself, up to 5 MB, with its format in the `Content-Type` header (`audio/webm`, `audio/mp4` or `audio/ogg`). The response contains the text, which is empty if no words were heard:

```json
{"text": "Rome in April with my two kids, flying from Tunis"}
```

The errors above from `500` to `504` also apply here, apart from the invalid answer. In addition:

| Error | Meaning |
| --- | --- |
| `400` | The recording is empty |
| `413` | The recording is too long |
| `415` | The recording's format is not supported |

### `POST /flight-searches`

Searches for flights that match a complete brief. The request body is `{"brief": {...}}`, with a brief from `/trip-requests`. When a city name matches several places, the response lists them, and the next request adds the chosen ones as `origin` and `destination`.

`status` in the response is one of:

| Status | Meaning |
| --- | --- |
| `found` | `offers` contains up to three offers |
| `no_flights` | There are no flights on these dates |
| `needs_start_date` | The brief has a month but no exact departure day |
| `dates_passed` | The departure date is in the past |
| `too_many_travellers` | There are more than nine travellers |
| `choose_origin`, `choose_destination` | The customer must pick one of `places`. If the list is empty, no airport was found |

The errors `500` to `504` have the same meaning as above, for Duffel instead of the model. `422` means that the brief is not valid or not complete.

## Tests

```bash
python -m pytest
```

The tests use simulated answers from the models and from Duffel, so they need neither an API key nor a network connection. They cover the brief's rules, the missing details, the questions in all three languages, voice messages, the flight search, timeouts, rate limits and invalid answers. GitHub Actions runs them on every pull request and on every push to `main`. If they pass, it also builds the Docker image, starts it without any key and checks that the web page answers.

## Document search dashboard

Plain HTML pages that show how each document is read, cut, found and evaluated, with the real code and index:

```powershell
python -m dashboard.server
```

Then open http://127.0.0.1:8002. It is only for developers: it can only be reached from your computer and is not in the Docker image. Searching and running the evaluation send the questions to Cloudflare. Searching also sends them to Groq. To count tokens, it downloads the tokenizer of BGE-M3 once (17 MB).

Each document has a visa label, such as tourist or study, in `app/rag/visas.py`. The search finds the visa in the question and skips the documents about another one. A question without a visa counts as tourist. On the Retrieval and "Models generation" pages, an LLM (Qwen on Groq) reads the question first and answers study, tourist, both or not clear. If that call fails, the words of the question decide, as they always do in the evaluations. The index script and the dashboard warn about a document without a label.

Under "Models generation", one page for each of three models writes an answer from the 5 texts that the search finds, or 4 for each visa if the question is about both, with every part of a list that was cut, and counts its questions, tokens and estimated cost. Each question goes to Groq to find its visa, to Cloudflare for the search, then to Groq or Cloudflare with the texts. Only the numbers are saved, in `index/model_usage.jsonl`, never the question or the answer. The customer app does not use these answers.

## Project structure

```text
app/
  main.py              Starts the app: joins the endpoints and the web page
  config.py            Settings from .env
  llm/                 Hosted and local model clients, and retries
  static/              Web page, written in plain HTML, CSS and JavaScript
  trips/               From a customer's message to flight offers
    api.py             API endpoints
    extractor.py       Conversation to checked brief
    speech.py          Voice recording to text
    schemas.py         Fields of the brief and their rules
    completeness.py    Which details are missing
    questions.py       Questions in French, Arabic and English
    prompts/           Instructions for the model
    flights/           Flight search with Duffel
  rag/                 Document search: parsing, chunks, vectors, search (not used by the app yet)
scripts/               Tools run by hand, such as the page that tests the document search
dashboard/             Local pages that show every step of the document search
evals/                 Labelled messages, and the script that measures accuracy
tests/                 Automated tests
Dockerfile             Recipe for the Docker image
```

## Status

The web page, the API, voice messages, the flight search and both model clients are in place and covered by automated tests with simulated answers. The quality of the answers from real models has not been measured yet.

Planned next: an evaluation on 50 labelled messages, comparing the hosted and local models on quality, cost and speed.

## License

Wijha's code is available under the [MIT License](LICENSE). Two things are not covered by it:

- the fonts [El Messiri](app/static/fonts/el-messiri-LICENSE.txt) and [Readex Pro](app/static/fonts/readex-pro-LICENSE.txt), which are under the SIL Open Font License
- the Wijha logo, which may not be reused without permission
