// schedule_picker.dart — "Schedule send": pick when an email goes out.
// Same quick choices as the website (Later today, Tomorrow morning, ...)
// plus any date and time. Used by Compose and by a scheduled email in Read.

import 'package:flutter/material.dart';

import '../theme.dart';

const _days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/// "Sat, 5 Dec, 8:00 AM"
String scheduleLabel(DateTime t) {
  final h = t.hour % 12 == 0 ? 12 : t.hour % 12;
  final m = t.minute.toString().padLeft(2, '0');
  final ampm = t.hour < 12 ? 'AM' : 'PM';
  return '${_days[t.weekday - 1]}, ${t.day} ${_months[t.month - 1]}, $h:$m $ampm';
}

DateTime _at(DateTime day, int hour) => DateTime(day.year, day.month, day.day, hour);

List<MapEntry<String, DateTime>> _choices() {
  final now = DateTime.now();
  final tomorrow = now.add(const Duration(days: 1));
  var daysToMonday = (DateTime.monday - now.weekday) % 7;
  if (daysToMonday == 0) daysToMonday = 7;
  final monday = now.add(Duration(days: daysToMonday));
  return [
    if (now.hour < 17) MapEntry('Later today', _at(now, 18)),
    MapEntry('Tomorrow morning', _at(tomorrow, 8)),
    MapEntry('Tomorrow afternoon', _at(tomorrow, 13)),
    if (daysToMonday != 1) MapEntry('Monday morning', _at(monday, 8)),
  ];
}

/// Any date and time (at least 1 minute from now, at most a year ahead).
Future<DateTime?> pickDateTime(BuildContext context, {DateTime? initial}) async {
  final now = DateTime.now();
  final start = initial ?? _at(now.add(const Duration(days: 1)), 8);
  final date = await showDatePicker(
    context: context,
    initialDate: start.isBefore(now) ? now : start,
    firstDate: DateTime(now.year, now.month, now.day),
    lastDate: now.add(const Duration(days: 365)),
    helpText: 'Send on',
  );
  if (date == null || !context.mounted) return null;
  final time = await showTimePicker(
    context: context,
    initialTime: TimeOfDay.fromDateTime(start),
    helpText: 'Send at',
  );
  if (time == null) return null;
  final picked = DateTime(date.year, date.month, date.day, time.hour, time.minute);
  if (picked.isBefore(DateTime.now().add(const Duration(minutes: 1)))) {
    if (context.mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Pick a time at least a minute from now.')));
    }
    return null;
  }
  return picked;
}

/// Bottom sheet with the quick choices and "Pick date & time".
Future<DateTime?> showSchedulePicker(BuildContext context) {
  return showModalBottomSheet<DateTime>(
    context: context,
    showDragHandle: true,
    builder: (sheet) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 4),
            child: Text('Schedule send', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: AppColors.ink)),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
            child: Text('Pick when this email goes out.', style: TextStyle(fontSize: 14, color: AppColors.muted)),
          ),
          for (final c in _choices())
            ListTile(
              leading: Icon(Icons.schedule, color: AppColors.primary),
              title: Text(c.key),
              trailing: Text(scheduleLabel(c.value), style: TextStyle(fontSize: 13, color: AppColors.muted)),
              onTap: () => Navigator.pop(sheet, c.value),
            ),
          const Divider(height: 1),
          ListTile(
            leading: Icon(Icons.edit_calendar_outlined, color: AppColors.primary),
            title: const Text('Pick date & time…'),
            onTap: () async {
              final picked = await pickDateTime(sheet);
              if (picked != null && sheet.mounted) Navigator.pop(sheet, picked);
            },
          ),
          const SizedBox(height: 8),
        ],
      ),
    ),
  );
}
