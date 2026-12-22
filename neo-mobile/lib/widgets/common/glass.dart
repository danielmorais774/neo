import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:flutter/physics.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../../config/theme.dart';

abstract final class Art {
  static const menu = '5444c';
  static const privacy = 'ffcec';
  static const close = 'fefd7';
  static const attach = '8489b';
  static const mic = 'b72fd';
  static const send = 'fc35a';
  static const down = '6b62d';
  static const chevron = 'ceeae';
  static const right = '43aa4';
  static const newChat = 'c7728';
  static const search = '48b65';
  static const agents = '0714a';
  static const message = '4db5e';
  static const plus = '94318';
  static const settings = '6c97a';
  static const lock = '079d3';
  static const memory = 'c5c13';
  static const server = '7a9ba';
  static const selected = '0bd19';
  static const automatic = 'fa0c3';
  static const audioModel = 'e085c';
  static const file = 'ff4e4';
  static const photos = '327ac';
  static const camera = '0826a';
  static const liveGlow = '82ced';
}

class NeoArt extends StatelessWidget {
  const NeoArt(this.asset, {super.key});
  final String asset;

  @override
  Widget build(BuildContext context) =>
      SvgPicture.asset('assets/figma/$asset.svg', excludeFromSemantics: true);
}

class Glass extends StatelessWidget {
  const Glass({
    super.key,
    required this.child,
    this.radius = 24,
    this.lit = false,
    this.blur = 0,
    this.clear = false,
  });

  final Widget child;
  final double radius;
  final bool lit;
  final double blur;
  final bool clear;

  @override
  Widget build(BuildContext context) {
    final corners = BorderRadius.circular(radius);
    final surface = DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: corners,
        border: Border.all(
          color: clear ? const Color(0x55ffffff) : const Color(0x72ffffff),
        ),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: clear
              ? const [Color(0x2cffffff), Color(0x13dedee6), Color(0x19a7a7b4)]
              : lit
              ? const [Color(0x48ffffff), Color(0x23dedee6), Color(0x2ba7a7b4)]
              : const [Color(0x25ffffff), Color(0x08ffffff), Color(0x16b9b9c4)],
        ),
      ),
      child: child,
    );
    return ClipRRect(
      borderRadius: corners,
      child: blur == 0
          ? surface
          : BackdropFilter(
              filter: ImageFilter.blur(sigmaX: blur, sigmaY: blur),
              child: surface,
            ),
    );
  }
}

class StatusBarBlur extends StatelessWidget {
  const StatusBarBlur({super.key});

  @override
  Widget build(BuildContext context) => IgnorePointer(
    child: ClipRect(
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
        // Mask the already blurred backdrop so the original content shows
        // through as the blur fades out.
        child: const DecoratedBox(
          decoration: BoxDecoration(
            backgroundBlendMode: BlendMode.dstIn,
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: [Colors.black, Colors.transparent],
            ),
          ),
        ),
      ),
    ),
  );
}

class GlassButton extends StatefulWidget {
  const GlassButton({
    super.key,
    required this.label,
    required this.onTap,
    this.asset,
    this.child,
    this.size = 44,
    this.width,
    this.lit = false,
    this.interactiveGlass = false,
  });

  final String label;
  final VoidCallback? onTap;
  final String? asset;
  final Widget? child;
  final double size;
  final double? width;
  final bool lit;
  final bool interactiveGlass;

  @override
  State<GlassButton> createState() => _GlassButtonState();
}

class _GlassButtonState extends State<GlassButton>
    with SingleTickerProviderStateMixin {
  late final AnimationController _press = AnimationController.unbounded(
    vsync: this,
    value: 1,
  );

  void _setPressed(bool pressed) {
    if (!widget.interactiveGlass || widget.onTap == null) return;
    if (MediaQuery.disableAnimationsOf(context)) {
      _press.value = 1;
      return;
    }
    _press.animateWith(
      SpringSimulation(
        const SpringDescription(mass: 1, stiffness: 500, damping: 24),
        _press.value,
        pressed ? 1.14 : 1.0,
        _press.velocity,
      ),
    );
  }

  @override
  void dispose() {
    _press.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    enabled: widget.onTap != null,
    label: widget.label,
    child: Tooltip(
      message: widget.label,
      excludeFromSemantics: true,
      child: AnimatedBuilder(
        animation: _press,
        builder: (context, child) =>
            Transform.scale(scale: _press.value, child: child),
        child: Opacity(
          opacity: widget.onTap == null ? .52 : 1,
          child: Glass(
            lit: widget.lit || widget.interactiveGlass,
            clear: widget.interactiveGlass,
            blur: widget.interactiveGlass ? 16 : 0,
            radius: widget.size / 2,
            child: Material(
              color: Colors.transparent,
              child: InkWell(
                onTap: widget.onTap,
                onHighlightChanged: _setPressed,
                splashColor: widget.interactiveGlass
                    ? Colors.transparent
                    : null,
                highlightColor: widget.interactiveGlass
                    ? Colors.white.withValues(alpha: .12)
                    : null,
                borderRadius: BorderRadius.circular(widget.size / 2),
                child: SizedBox(
                  width: widget.width ?? widget.size,
                  height: widget.size,
                  child: Center(
                    child: ExcludeSemantics(
                      child: widget.child ?? NeoArt(widget.asset!),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

class NeoHeader extends StatelessWidget {
  const NeoHeader({
    super.key,
    required this.title,
    required this.onMenu,
    required this.onPrivacy,
  });
  final String? title;
  final VoidCallback onMenu;
  final VoidCallback onPrivacy;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(20, 6, 20, 0),
    child: Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        GlassButton(
          asset: Art.menu,
          label: 'Abrir menu',
          onTap: onMenu,
          interactiveGlass: true,
        ),
        if (title case final title?)
          Text(
            title,
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
          ),
        GlassButton(
          asset: Art.privacy,
          label: 'Privacidade',
          onTap: onPrivacy,
          interactiveGlass: true,
        ),
      ],
    ),
  );
}

class NeoBadge extends StatelessWidget {
  const NeoBadge({super.key, this.asset, this.text, this.size = 36});
  final String? asset;
  final String? text;
  final double size;

  @override
  Widget build(BuildContext context) => Container(
    width: size,
    height: size,
    alignment: Alignment.center,
    decoration: BoxDecoration(
      color: NeoColors.selected,
      borderRadius: BorderRadius.circular(11),
    ),
    child: asset != null
        ? NeoArt(asset!)
        : Text(
            text ?? 'N',
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
  );
}

class NeoAction extends StatelessWidget {
  const NeoAction(this.label, this.onTap, {super.key, this.primary = false});
  final String label;
  final VoidCallback? onTap;
  final bool primary;

  @override
  Widget build(BuildContext context) {
    final content = Material(
      type: MaterialType.transparency,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(21),
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 47),
          child: Center(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
              child: Text(
                label,
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: primary ? NeoColors.panel : NeoColors.text,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ),
        ),
      ),
    );
    return Opacity(
      opacity: onTap == null ? .55 : 1,
      child: primary
          ? DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(21),
                border: Border.all(color: NeoColors.text),
                gradient: const LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [Color(0xfffafafe), Color(0xffd6d6db)],
                ),
              ),
              child: content,
            )
          : Glass(radius: 20, lit: true, child: content),
    );
  }
}

Future<T?> showNeoSheet<T>(
  BuildContext context, {
  required String title,
  required String subtitle,
  required WidgetBuilder content,
  bool graphite = false,
}) => showModalBottomSheet<T>(
  context: context,
  isScrollControlled: true,
  useSafeArea: true,
  backgroundColor: Colors.transparent,
  barrierColor: Colors.black54,
  builder: (context) => Glass(
    radius: 32,
    blur: 18,
    child: DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: graphite
              ? const [Color(0xf5232326), Color(0xf5141416)]
              : const [Color(0xdc101011), Color(0xf5080809)],
        ),
      ),
      child: SafeArea(
        top: false,
        minimum: const EdgeInsets.only(bottom: 16),
        child: Padding(
          padding: EdgeInsets.fromLTRB(
            24,
            10,
            24,
            10 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Center(
                  child: Container(
                    width: 44,
                    height: 4,
                    decoration: BoxDecoration(
                      color: Colors.white54,
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        title,
                        style: Theme.of(context).textTheme.titleLarge,
                      ),
                    ),
                    GlassButton(
                      asset: Art.close,
                      label: 'Fechar',
                      onTap: () => Navigator.pop(context),
                    ),
                  ],
                ),
                const SizedBox(height: 5),
                Text(
                  subtitle,
                  style: const TextStyle(color: NeoColors.muted, fontSize: 14),
                ),
                const SizedBox(height: 13),
                content(context),
              ],
            ),
          ),
        ),
      ),
    ),
  ),
);

class SheetOption extends StatelessWidget {
  const SheetOption({
    super.key,
    required this.asset,
    required this.title,
    this.subtitle,
    this.trailing,
    this.selected = false,
    this.onTap,
  });

  final String asset;
  final String title;
  final String? subtitle;
  final Widget? trailing;
  final bool selected;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 7),
    child: Material(
      color: selected ? NeoColors.selected : const Color(0xff19191b),
      borderRadius: BorderRadius.circular(17),
      child: ListTile(
        dense: true,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(17)),
        minTileHeight: 58,
        contentPadding: const EdgeInsets.symmetric(horizontal: 10),
        minLeadingWidth: 36,
        horizontalTitleGap: 10,
        leading: NeoBadge(asset: asset),
        title: Text(
          title,
          style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
        ),
        subtitle: subtitle == null
            ? null
            : Text(
                subtitle!,
                style: const TextStyle(color: NeoColors.muted, fontSize: 12),
              ),
        trailing: trailing ?? (selected ? const NeoArt(Art.selected) : null),
        onTap: onTap,
      ),
    ),
  );
}
