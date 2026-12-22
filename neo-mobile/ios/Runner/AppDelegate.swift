import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    let voiceActivity = FlutterMethodChannel(
      name: "neo_mobile/voice_activity",
      binaryMessenger: engineBridge.applicationRegistrar.messenger()
    )
    voiceActivity.setMethodCallHandler { call, result in
      guard call.method == "testVoiceActivity" else {
        result(FlutterMethodNotImplemented)
        return
      }
      guard #available(iOS 18.0, *) else {
        result(FlutterError(code: "unsupported", message: "Este teste requer iOS 18 ou posterior.", details: nil))
        return
      }
      Task { @MainActor in
        do {
          result(try await NeoVoiceSession.run(requestPermissions: true))
        } catch is CancellationError {
          result(nil)
        } catch {
          result(FlutterError(code: "voice_activity", message: error.localizedDescription, details: nil))
        }
      }
    }
  }
}
