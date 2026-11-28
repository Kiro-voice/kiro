// Runs in the browser's audio thread: collects mic samples and hands them to the page.
class MicCapture extends AudioWorkletProcessor {
  process(inputs) {
    const samples = inputs[0][0];
    if (samples) this.port.postMessage(samples.slice());
    return true;
  }
}
registerProcessor("mic-capture", MicCapture);
