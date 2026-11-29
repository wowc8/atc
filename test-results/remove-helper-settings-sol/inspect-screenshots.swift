import Foundation
import Vision
import AppKit
for path in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath: path)
    let image = NSImage(contentsOf: url)!
    var rect = NSRect(origin: .zero, size: image.size)
    let cg = image.cgImage(forProposedRect: &rect, context: nil, hints: nil)!
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    try VNImageRequestHandler(cgImage: cg).perform([request])
    let text = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    print("IMAGE \(url.lastPathComponent) \(cg.width)x\(cg.height)\n\(text)\n")
    if text.count < 100 { exit(1) }
    if url.lastPathComponent == "05-codex-settings.png" {
        if !text.contains("Codex Runtime") || text.contains("Provider Helper Subagents") { exit(1) }
    }
    if url.lastPathComponent == "03-usage-token-reporting.png" {
        if !text.lowercased().contains("token usage") || !text.contains("12k") { exit(1) }
    }
}
