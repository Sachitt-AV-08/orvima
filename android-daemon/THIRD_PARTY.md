# What the phone app uses from others

- **ONNX Runtime** by Microsoft (MIT): runs Orvima's voice on the phone.
- **Supertonic 3** by Supertone Inc. ([OpenRAIL-M](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE)): the voice
  itself. It is not part of the app. The app fetches it once, when you ask for it, from a
  [copy made smaller](https://huggingface.co/csukuangfj2/sherpa-onnx-supertonic-3-tts-int8-2026-05-11), and checks that every
  file is exactly the expected one. The licence has rules for its use: for example, not to deceive or harm people, and to say
  that a voice is made by a machine where that matters.
- **OkHttp** by Square (Apache 2.0): the connections.
- **Google code scanner** (Google Play services, under Google's own terms): reads the code that links the phone to your computer,
  so that the app needs no camera permission. Without Play services, type the code instead.
- **Geologica** (SIL Open Font License): the letters.
