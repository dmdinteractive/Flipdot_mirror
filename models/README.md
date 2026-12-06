# Person model

`selfie_segmentation_landscape.tflite` is Google's MediaPipe Selfie
Segmentation model (landscape variant). It takes a 256×144 RGB image and
returns a 256×144 map of how likely each pixel is to be part of a person.
FlipdotMirror's **People** mode runs it with LiteRT (the `ai-edge-litert`
package) on every camera frame. It takes a few milliseconds on an Apple Silicon Mac.

- Source: npm package `@mediapipe/selfie_segmentation` version 0.1.1675465747
- Copyright Google LLC, licensed under the Apache License 2.0
  (see `LICENSE-Apache-2.0.txt`). Redistributed here unmodified.
- SHA-256: `4aafe6223bb8dac6fac8ca8ed56852870a33051ef3f6238822d282a109962894`

It is included in the repository (250 KB) so installing needs no extra
download, and the mirror keeps working if Google moves the file.
