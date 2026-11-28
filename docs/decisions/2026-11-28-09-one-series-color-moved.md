# One series color of the dark theme moved

Date: 28 November 2026

## Context

The design gives six series colors for each theme. Each set was checked against the card surface of its theme: a lightness band, a floor for chroma, the distance between neighbors with and without color blindness, and contrast.

The light set passes as given. In the dark set the sixth color, `#A8BB3A`, sits at lightness 0.754, above the band of 0.48 to 0.70.

## Decision

The sixth dark color is `#95A71D`: same hue and chroma, lightness 0.69. The set then passes every check. The closest pair under simulated color blindness is at 12.0, with a floor of 8.

Color is never the only carrier in any case. A line that is not verified is drawn with hollow marks, every chart has its table, and every status has its own shape and word.

## Risk

A small visible difference from the design. Recorded here so nobody changes it back.
