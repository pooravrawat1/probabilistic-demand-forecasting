# local slide deck

A browser presentation of the completed probabilistic demand forecasting study. It is self-contained and does not load fonts, scripts, charts, or data from the network.

The [speaker script](speaker_script.md) follows all 12 slides, with timing, spoken text, transitions, and likely questions.

From the repository root:

```sh
python3 -m http.server 8000
```

Open [http://localhost:8000/presentation/](http://localhost:8000/presentation/) and use the left/right arrow keys or the on-screen buttons. Space advances, `f` toggles fullscreen, and the browser's print command can save the deck as a landscape PDF.

The numerical source is [the presentation brief](../docs/presentation_brief.md), which documents results from the `milestone-6-final-test` branch. The deck uses those recorded results without running the model or touching the frozen final-test artifacts.
