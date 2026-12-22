import Foundation
import PDFKit

// Argus supplies a bounded PDF snapshot on stdin and expects UTF-8 pages
// delimited by form feeds. It uses page 129 as a sentinel for its page budget.
let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.count == 8,
      arguments[0] == "-l",
      let pageLimit = Int(arguments[1]), (1...129).contains(pageLimit),
      Array(arguments.dropFirst(2)) == ["-enc", "UTF-8", "-eol", "unix", "-", "-"] else {
    exit(2)
}

let maxInput = 1_048_576
var data = Data()
while data.count <= maxInput {
    guard let chunk = try? FileHandle.standardInput.read(upToCount: min(65_536, maxInput + 1 - data.count)),
          !chunk.isEmpty else { break }
    data.append(chunk)
}
guard !data.isEmpty, data.count <= maxInput, let document = PDFDocument(data: data),
      !document.isLocked, document.pageCount > 0 else {
    exit(2)
}

let maxOutput = 65_536
var outputBytes = 0
for number in 0..<min(pageLimit, document.pageCount) {
    guard let page = document.page(at: number) else { exit(2) }
    let text = (page.string ?? "")
        .replacingOccurrences(of: "\r\n", with: "\n")
        .replacingOccurrences(of: "\r", with: "\n")
        .replacingOccurrences(of: "\u{0c}", with: "\n")
    let bytes = Data((text + "\u{0c}").utf8)
    outputBytes += bytes.count
    // Let Argus observe its own output budget and return the corresponding cut.
    if outputBytes > maxOutput {
        try FileHandle.standardOutput.write(contentsOf: Data(repeating: 32, count: maxOutput + 1))
        exit(0)
    }
    try FileHandle.standardOutput.write(contentsOf: bytes)
}
