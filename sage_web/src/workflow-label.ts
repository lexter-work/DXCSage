const labels: Record<string, string> = {
  sap_readiness_check: 'SAP Readiness Check',
  sap_obsolete_tcodes: 'Obsolete transaction codes',
  sap_sum_status: 'SUM status',
  sap_role_auth_review: 'Role authorization review',
  sap_role_auth_change: 'Role authorization change',
  sap_user_role_review: 'User role review',
  sap_user_role_change: 'User role change',
  sap_user_sod_check: 'Segregation of duties check',
  sap_addon_uninstall_guide: 'Add-on uninstall analysis',
  sap_record_policy_review: 'Record policy review',
  sap_auth_requirements: 'SAP authorization requirements',
}

export function workflowLabel(name: string) {
  const words = name.replaceAll('_', ' ').replace(/^sap\b/, 'SAP')
  return labels[name] ?? words.charAt(0).toUpperCase() + words.slice(1)
}
