import Foundation
import PDFKit

let input = FileHandle.standardInput
let output = FileHandle.standardOutput
let maximumInput = 1_048_576
let maximumPages = 128
let maximumOutput = 65_536

func readExactly(_ size: Int) throws -> Data {
    var data = Data()
    while data.count < size {
        guard let block = try input.read(upToCount: size - data.count), !block.isEmpty else { break }
        data.append(block)
    }
    return data
}

func extract(_ snapshot: Data) -> Data {
    guard snapshot.starts(with: "%PDF-".utf8), let document = PDFDocument(data: snapshot) else {
        return Data("F\0".utf8)
    }
    if document.isLocked { return Data("E\0".utf8) }
    if document.pageCount > maximumPages { return Data("L\0".utf8) }
    guard document.pageCount > 0 else { return Data("F\0".utf8) }
    var result = Data("P".utf8)
    for number in 0..<document.pageCount {
        guard let page = document.page(at: number) else { return Data("F\0".utf8) }
        let text = (page.string ?? "")
            .replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
            .replacingOccurrences(of: "\u{0c}", with: "\n")
        guard !text.utf8.contains(0) else { return Data("F\0".utf8) }
        guard result.count + text.utf8.count <= maximumOutput else { return Data("L\0".utf8) }
        result.append(contentsOf: text.utf8)
        result.append(12)
    }
    result.append(0)
    return result
}

guard Array(CommandLine.arguments.dropFirst()) == ["--argus-pdf-batch-v1"] else { exit(2) }
while true {
    let header = try readExactly(4)
    if header.isEmpty { break }
    guard header.count == 4 else { exit(2) }
    let length = header.reduce(0) { ($0 << 8) | Int($1) }
    guard (1...maximumInput).contains(length) else { exit(2) }
    let snapshot = try readExactly(length)
    guard snapshot.count == length else { exit(2) }
    let result = autoreleasepool { extract(snapshot) }
    try output.write(contentsOf: result)
}
