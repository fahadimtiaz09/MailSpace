// domain.dart — a customer's own domain (public_domain() in domains.py).

class DnsRecord {
  final String type;    // "TXT"
  final String host;    // "_domailit"
  final String value;   // "domailit-verify=…"
  final String purpose; // "Proves you own this domain"

  DnsRecord({required this.type, required this.host, required this.value, required this.purpose});

  factory DnsRecord.fromJson(Map<String, dynamic> json) => DnsRecord(
        type: json['type'] as String? ?? 'TXT',
        host: json['host'] as String? ?? '',
        value: json['value'] as String? ?? '',
        purpose: json['purpose'] as String? ?? '',
      );
}

/// A DNS record for sending/receiving outside email (Gmail, Outlook, …).
class OutsideRecord {
  final String record;   // DKIM | SPF | Receiving MX
  final String type;     // TXT | MX | CNAME
  final String host;
  final String value;
  final int? priority;
  final String status;   // not_started | pending | verified | failed
  final String purpose;

  OutsideRecord({required this.record, required this.type, required this.host, required this.value,
      this.priority, required this.status, required this.purpose});

  bool get isVerified => status == 'verified';

  factory OutsideRecord.fromJson(Map<String, dynamic> json) => OutsideRecord(
        record: json['record'] as String? ?? '',
        type: json['type'] as String? ?? '',
        host: json['host'] as String? ?? '@',
        value: json['value'] as String? ?? '',
        priority: json['priority'] is int ? json['priority'] as int : null,
        status: json['status'] as String? ?? 'not_started',
        purpose: json['purpose'] as String? ?? '',
      );
}

/// Outside email for a domain: locked | not_set_up | unavailable | failed | pending | partial | active
class OutsideEmail {
  final String status;
  final bool canSend;
  final bool canReceive;
  final List<OutsideRecord> records;
  final String message;

  OutsideEmail({this.status = 'locked', this.canSend = false, this.canReceive = false,
      this.records = const [], this.message = ''});

  factory OutsideEmail.fromJson(Map<String, dynamic>? json) => json == null
      ? OutsideEmail()
      : OutsideEmail(
          status: json['status'] as String? ?? 'locked',
          canSend: json['can_send'] == true,
          canReceive: json['can_receive'] == true,
          records: (json['records'] as List? ?? [])
              .map((r) => OutsideRecord.fromJson(r as Map<String, dynamic>))
              .toList(),
          message: json['message'] as String? ?? '',
        );
}

/// An address created on a verified domain, e.g. info@yourbusiness.com
class DomainAddress {
  final String id;
  final String email;

  DomainAddress({required this.id, required this.email});

  factory DomainAddress.fromJson(Map<String, dynamic> json) =>
      DomainAddress(id: json['id'] as String, email: json['email'] as String);
}

class Domain {
  final String id;
  final String name;      // yourbusiness.com
  final String status;    // 'pending' or 'verified'
  final DateTime? createdAt;
  final DateTime? verifiedAt;
  final List<DnsRecord> dnsRecords;
  final List<DomainAddress> addresses;
  final OutsideEmail outside;

  Domain({
    required this.id,
    required this.name,
    required this.status,
    this.createdAt,
    this.verifiedAt,
    this.dnsRecords = const [],
    this.addresses = const [],
    OutsideEmail? outside,
  }) : outside = outside ?? OutsideEmail();

  bool get isVerified => status == 'verified';

  factory Domain.fromJson(Map<String, dynamic> json) => Domain(
        id: json['id'] as String,
        name: json['name'] as String,
        status: json['status'] as String? ?? 'pending',
        createdAt: json['created_at'] is String ? DateTime.tryParse(json['created_at'])?.toLocal() : null,
        verifiedAt: json['verified_at'] is String ? DateTime.tryParse(json['verified_at'])?.toLocal() : null,
        dnsRecords: (json['dns_records'] as List? ?? [])
            .map((r) => DnsRecord.fromJson(r as Map<String, dynamic>))
            .toList(),
        addresses: (json['addresses'] as List? ?? [])
            .map((a) => DomainAddress.fromJson(a as Map<String, dynamic>))
            .toList(),
        outside: OutsideEmail.fromJson(json['outside'] as Map<String, dynamic>?),
      );
}
