import 'package:flutter/material.dart';

abstract final class NeoColors {
  static const background = Color(0xff030303);
  static const panel = Color(0xff19191b);
  static const selected = Color(0xff363638);
  static const line = Color(0xff3c3c41);
  static const text = Color(0xfff3f3f8);
  static const muted = Color(0xffb9b9c4);
}

abstract final class NeoTheme {
  static ThemeData get dark => ThemeData(
    brightness: Brightness.dark,
    scaffoldBackgroundColor: NeoColors.background,
    colorScheme: const ColorScheme.dark(
      primary: NeoColors.text,
      surface: NeoColors.panel,
      onSurface: NeoColors.text,
      onPrimary: NeoColors.background,
    ),
    dividerColor: NeoColors.line,
    inputDecorationTheme: const InputDecorationTheme(
      border: InputBorder.none,
      hintStyle: TextStyle(color: NeoColors.muted),
    ),
    textTheme: const TextTheme(
      bodyMedium: TextStyle(color: NeoColors.text, fontSize: 15, height: 1.45),
      titleLarge: TextStyle(
        color: NeoColors.text,
        fontSize: 25,
        fontWeight: FontWeight.w700,
      ),
    ),
  );
}
