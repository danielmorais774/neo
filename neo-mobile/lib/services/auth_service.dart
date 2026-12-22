import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

class DeviceAccount {
  const DeviceAccount({
    required this.token,
    required this.deviceId,
    required this.userId,
    required this.name,
  });

  final String token;
  final String deviceId;
  final String userId;
  final String name;
}

class AuthService {
  AuthService(this._prefs, {FlutterSecureStorage? storage})
    : _storage = storage ?? const FlutterSecureStorage();

  final SharedPreferences _prefs;
  final FlutterSecureStorage _storage;

  Future<String> deviceId() async {
    const key = 'paired_device_id';
    final saved = _prefs.getString(key);
    if (saved != null) return saved;
    final id = 'neo-mobile-${const Uuid().v4()}';
    await _prefs.setString(key, id);
    return id;
  }

  String _key(String authority) => 'neo-mobile.account.$authority';
  String _voiceKey(String authority) => 'neo-mobile.voice.$authority';

  Future<DeviceAccount?> account(String authority) async {
    final raw = await _storage.read(key: _key(authority));
    if (raw == null) return null;
    final data = jsonDecode(raw) as Map<String, dynamic>;
    return DeviceAccount(
      token: data['token'] as String,
      deviceId: data['device_id'] as String,
      userId: data['user_id'] as String,
      name: data['name'] as String,
    );
  }

  Future<void> save(String authority, DeviceAccount account) => _storage.write(
    key: _key(authority),
    value: jsonEncode({
      'token': account.token,
      'device_id': account.deviceId,
      'user_id': account.userId,
      'name': account.name,
    }),
  );

  Future<void> remove(String authority) =>
      _storage.delete(key: _key(authority));

  Future<String?> voiceKey(Uri voice) =>
      _storage.read(key: _voiceKey(voice.toString()));

  Future<void> saveVoiceKey(Uri voice, String key) => key.isEmpty
      ? _storage.delete(key: _voiceKey(voice.toString()))
      : _storage.write(key: _voiceKey(voice.toString()), value: key);
}
