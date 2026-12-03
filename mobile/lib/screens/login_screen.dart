// login_screen.dart — wireframe A3 · Log in
// Uses the REAL server: ApiClient.instance.login(...)  →  POST /api/auth/login
//
//   Back arrow           → A1 Welcome
//   Forgot password?     → A4  (route '/forgot', coming later)
//   Log in (success)     → Inbox (route '/home')
//   Create an account    → A2 Sign up (route '/signup')

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../services/push_service.dart';
import '../theme.dart';
import '../widgets/theme_button.dart';
import '../widgets/brand.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _loginCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();

  bool _hidePassword = true; // eye icon
  bool _loading = false;     // true while waiting for the server

  /// Opened from "Add another account": the accounts already here stay signed in.
  bool get _adding {
    final args = ModalRoute.of(context)?.settings.arguments;
    return args is Map && args['add'] == true;
  }
  String? _error;            // red message box (null = hidden)

  @override
  void dispose() {
    _loginCtrl.dispose();
    _passwordCtrl.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    FocusScope.of(context).unfocus(); // close the keyboard

    final login = _loginCtrl.text.trim();
    final password = _passwordCtrl.text;
    if (login.isEmpty || password.isEmpty) {
      setState(() => _error = 'Enter your username and password.');
      return;
    }

    setState(() {
      _loading = true;
      _error = null;
    });

    try {
      try {
        await ApiClient.instance.login(login, password, add: _adding);
      } on TwoFactorRequired {
        if (!mounted) return;
        setState(() => _loading = false);
        final ok = await _askTwoFactorCode();
        if (ok != true) return; // cancelled
      }
      if (_adding) await PushService.instance.beforeSwitch(); // notifications follow the new account
      if (!mounted) return;
      // Go to the inbox and remove Welcome/Login from the back stack,
      // so the phone's back button doesn't return to the login page.
      Navigator.pushNamedAndRemoveUntil(context, '/home', (route) => false);
    } on ApiException catch (e) {
      setState(() => _error = e.message); // e.g. "Wrong username or password."
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  /// Two-step verification: asks for the code from the authenticator app.
  /// Returns true when the server accepted it (the login is complete).
  Future<bool?> _askTwoFactorCode() {
    final codeCtrl = TextEditingController();
    String? error;
    bool busy = false;
    return showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialog) {
          Future<void> verify() async {
            if (busy) return;
            final code = codeCtrl.text.trim();
            if (code.isEmpty) {
              setDialog(() => error = 'Enter the code from your authenticator app.');
              return;
            }
            setDialog(() {
              busy = true;
              error = null;
            });
            try {
              await ApiClient.instance.loginTwoFactor(code);
              if (ctx.mounted) Navigator.pop(ctx, true);
            } on ApiException catch (e) {
              setDialog(() {
                busy = false;
                error = e.message;
              });
            }
          }

          return AlertDialog(
            icon: Icon(Icons.lock_outline, color: AppColors.primary),
            title: const Text('Two-step verification'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Open your authenticator app and enter the 6-digit code for DoMailit. '
                  'Lost your phone? Enter a backup code.',
                  style: TextStyle(fontSize: 14, color: AppColors.muted),
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: codeCtrl,
                  autofocus: true,
                  keyboardType: TextInputType.visiblePassword,
                  autofillHints: const [AutofillHints.oneTimeCode],
                  textAlign: TextAlign.center,
                  maxLength: 12,
                  style: const TextStyle(fontSize: 22, letterSpacing: 6),
                  decoration: const InputDecoration(hintText: '123456', counterText: ''),
                  onChanged: (v) {
                    if (RegExp(r'^\d{6}$').hasMatch(v.trim())) verify(); // 6 digits: send right away
                  },
                  onSubmitted: (_) => verify(),
                ),
                if (error != null) ...[
                  const SizedBox(height: 8),
                  Text(error!, style: TextStyle(color: AppColors.error, fontSize: 13)),
                ],
              ],
            ),
            actions: [
              TextButton(
                onPressed: busy ? null : () => Navigator.pop(ctx, false),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: busy ? null : verify,
                child: busy
                    ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                    : const Text('Verify'),
              ),
            ],
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        actions: const [ThemeButton(), SizedBox(width: 12)], // 🌙 / ☀️ like the website
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(24, 8, 24, 28),
          children: [
            const Align(alignment: Alignment.centerLeft, child: BrandLockup(logoWidth: 30, fontSize: 22)),
            const SizedBox(height: 28),
            Text(
              _adding ? 'Add another account' : 'Welcome back',
              style: TextStyle(fontSize: 28, fontWeight: FontWeight.w700, color: AppColors.ink),
            ),
            const SizedBox(height: 4),
            Text(
              _adding
                  ? 'You\'ll stay logged in to your other accounts and can switch from your profile picture.'
                  : 'Log in to open your inbox.',
              style: TextStyle(fontSize: 15, color: AppColors.muted),
            ),
            const SizedBox(height: 24),

            // ① Error box — only visible when there is an error
            if (_error != null) ...[
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                decoration: BoxDecoration(
                  color: AppColors.errorSoft,
                  border: Border.all(color: AppColors.error, width: 1.5),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(_error!, style: TextStyle(color: AppColors.error, fontSize: 14)),
              ),
              const SizedBox(height: 16),
            ],

            // Username or email
            const _Label('Username or email'),
            TextField(
              controller: _loginCtrl,
              keyboardType: TextInputType.emailAddress,
              autocorrect: false,
              enableSuggestions: false,
              textInputAction: TextInputAction.next,
              decoration: const InputDecoration(hintText: 'username or username@domailit.com'),
            ),
            const SizedBox(height: 16),

            // ② Password with eye button
            const _Label('Password'),
            TextField(
              controller: _passwordCtrl,
              obscureText: _hidePassword,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _loading ? null : _submit(),
              decoration: InputDecoration(
                suffixIcon: IconButton(
                  tooltip: _hidePassword ? 'Show password' : 'Hide password',
                  icon: Icon(_hidePassword ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                  onPressed: () => setState(() => _hidePassword = !_hidePassword),
                ),
              ),
            ),

            // ③ Forgot password? (right side)
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(
                onPressed: () => Navigator.pushNamed(context, '/forgot'),
                child: const Text('Forgot password?'),
              ),
            ),
            const SizedBox(height: 8),

            // Log in button — shows a spinner while waiting
            FilledButton(
              onPressed: _loading ? null : _submit,
              child: _loading
                  ? const SizedBox(
                      width: 22,
                      height: 22,
                      child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white),
                    )
                  : const Text('Log in'),
            ),
            if (_loading) ...[
              const SizedBox(height: 10),
              Text(
                'Connecting… the first login can take up to a minute if the server was asleep.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 12, color: AppColors.muted),
              ),
            ],
            const SizedBox(height: 32),

            // ⑤ New to DoMailit? Create an account
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                const Text('New to DoMailit? ', style: TextStyle(fontSize: 14)),
                TextButton(
                  onPressed: () => Navigator.pushReplacementNamed(context, '/signup',
                      arguments: _adding ? {'add': true} : null),
                  style: TextButton.styleFrom(padding: EdgeInsets.zero, minimumSize: const Size(0, 44)),
                  child: const Text('Create an account'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Small bold label above a text box.
class _Label extends StatelessWidget {
  final String text;
  const _Label(this.text);

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Text(text, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
      );
}
