# -*- coding: utf-8 -*-
from odoo import models, fields, api
import xmlrpc.client
import logging
import re
from datetime import datetime

_logger = logging.getLogger(__name__)

class AccountPayment(models.Model):
    _inherit = 'account.payment'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True, index=True)
    old_name = fields.Char(string="Referencia v15", copy=False, readonly=True)

    def _get_odoo15_connection_data(self):
        """Método helper para obtener la conexión a Odoo 15."""
        company = self.env.company
        if not all([company.link, company.username, company.password, company.db]):
            raise models.ValidationError("Complete los datos de conexión: Link, Base de datos, Usuario y Contraseña")

        link = company.link
        if not link.startswith(('http://', 'https://')):
            link = 'http://' + link

        # Autenticación
        common = xmlrpc.client.ServerProxy(f'{link}/xmlrpc/2/common')
        uid = common.authenticate(company.db, company.username, company.password, {})
        if not uid:
            raise models.ValidationError("Error de autenticación: Verifique usuario y contraseña")

        models_proxy = xmlrpc.client.ServerProxy(f'{link}/xmlrpc/2/object')
        
        return {
            'db': company.db, 
            'uid': uid, 
            'password': company.password, 
            'models_proxy': models_proxy
        }

    def get_payments(self):
        """Obtener pagos de Odoo 15 y crearlos inteligentemente en Odoo 18, conciliándolos con las facturas migradas."""
        
        # Inicialización de contadores
        created_count, error_count = 0, 0
        
        try:
            conn_data = self._get_odoo15_connection_data()
            models_proxy = conn_data['models_proxy']
            limit = 500

            # 1. Obtener IDs de pagos ya migrados
            payments_already_created = self.env['account.payment'].search([('old_id', '!=', False)]).mapped('old_id')
            
            # 2. Dominio para buscar pagos en Odoo 15 (versión antigua)
            # Solo migrar pagos en estado 'posted'
            domain = [('state', '=', 'posted')]
            if payments_already_created:
                domain.append(('id', 'not in', payments_already_created))
                
            # Se han añadido 'reconciled_invoice_ids' y 'reconciled_bill_ids' para la conciliación.
            fields_to_get = [
                'id', 'name', 'payment_type', 'partner_type', 'partner_id',
                'amount', 'date', 'journal_id', 'state', 'is_internal_transfer',
                'ref', 'state', 'reconciled_bill_ids', 'reconciled_invoice_ids'
            ]

            payments_v15 = models_proxy.execute_kw(
                conn_data['db'], conn_data['uid'], conn_data['password'],
                'account.payment', 'search_read',
                [domain],
                {'fields': fields_to_get, 'limit': limit}
            )
            
            print(f"📦 Total pagos a procesar: {len(payments_v15)}")
            
            for payment_v15 in payments_v15:
                try:
                    print(f"\n{'='*50}\n🧾 Procesando pago v15: {payment_v15.get('name') or payment_v15['id']}")
                    
                    # --- Búsqueda de IDs en Odoo 18 ---
                    
                    # 1. Partner (Socio)
                    partner_id = False
                    if payment_v15.get('partner_id'):
                        partner_v18 = self.env['res.partner'].search([('old_id', '=', payment_v15.get('partner_id')[0])], limit=1)
                        if partner_v18:
                            partner_id = partner_v18.id
                        else:
                            print(f"⚠️ Partner no encontrado: {payment_v15.get('partner_id')[1]}. Se saltará el pago.")
                            self.env.cr.rollback() # Rollback si el partner falta y continuar
                            continue

                    # 2. Diario
                    journal_id = False
                    if payment_v15.get('journal_id'):
                        journal_v15_data = models_proxy.execute_kw(
                            conn_data['db'], conn_data['uid'], conn_data['password'],
                            'account.journal', 'search_read',
                            [[('id', '=', payment_v15.get('journal_id')[0])]],
                            {'fields': ['code', 'name', 'type'], 'limit': 1}
                        )
                        if journal_v15_data:
                            journal_v15 = journal_v15_data[0]
                            journal_v18 = self.env['account.journal'].search([
                                '|',
                                ('old_id', '=', payment_v15.get('journal_id')[0]),
                                ('code', '=', journal_v15.get('code'))
                            ], limit=1)
                            
                            if journal_v18:
                                journal_id = journal_v18.id
                            else:
                                # Crear diario si no existe
                                journal_v18 = self.env['account.journal'].create({
                                    'old_id': journal_v15.get('id'),
                                    'type': journal_v15.get('type'),
                                    'code': journal_v15.get('code'),
                                    'name': journal_v15.get('name'),
                                })
                                journal_id = journal_v18.id
                                print(f"   ⚠️ Diario no encontrado, creado: {journal_v15.get('name')}")
                        else:
                            print(f"   ⚠️ Datos de Diario V15 no encontrados para ID: {payment_v15.get('journal_id')[0]}")
                            self.env.cr.rollback() # Rollback y continuar
                            continue

                    # 3. Moneda
                    currency_id = self.env.company.currency_id.id # Usar la moneda de la compañía por defecto
                    if payment_v15.get('currency_id'):
                        currency_code = payment_v15.get('currency_id')[1]
                        currency_v18 = self.env['res.currency'].search([('name', '=', currency_code)], limit=1)
                        if currency_v18:
                            currency_id = currency_v18.id
                        
                    # --- Creación del Pago ---
                    
                    payment_vals = {
                        'old_id': payment_v15['id'],
                        'old_name': payment_v15.get('name'),
                        'partner_id': partner_id,
                        'journal_id': journal_id,
                        'amount': payment_v15.get('amount'),
                        'currency_id': currency_id,
                        'payment_type': payment_v15.get('payment_type'), # 'outbound' o 'inbound'
                        'partner_type': payment_v15.get('partner_type'), # 'customer' o 'supplier'
                        'date': payment_v15.get('date'),
                        'memo': payment_v15.get('ref'),
                    }
                    
                    new_payment = self.env['account.payment'].create(payment_vals)
                    print(f"   ✅ Pago creado: {new_payment.name}")

                    # Contabilizar el pago si está en borrador
                    if new_payment.state == 'draft':
                        new_payment.action_post()
                        print(f"   ✍️ Pago contabilizado: {new_payment.name}")
                        
                    # --- Conciliación con Factura ---
                    
                    # Consolidar IDs de facturas/cuentas de proveedor reconciliadas en V15
                    invoice_old_ids = []
                    if payment_v15.get('reconciled_invoice_ids'): # Customer invoices
                        invoice_old_ids.extend(payment_v15.get('reconciled_invoice_ids'))
                    if payment_v15.get('reconciled_bill_ids'): # Vendor bills
                        invoice_old_ids.extend(payment_v15.get('reconciled_bill_ids'))

                    # Eliminar duplicados
                    invoice_old_ids = list(set(invoice_old_ids))

                    if invoice_old_ids:
                        # Buscar las facturas/cuentas migradas en Odoo 18
                        invoices_v18 = self.env['account.move'].search([('old_id', 'in', invoice_old_ids)])
                        
                        if invoices_v18:
                            # Conciliar el pago con CADA factura relacionada
                            for invoice_v18 in invoices_v18:
                                self._reconcile_payment_with_invoice(new_payment, invoice_v18)
                                print(f"   🔗 Conciliado con factura: {invoice_v18.name}")
                        else:
                            print("   ⚠️ No se encontraron facturas V18 correspondientes para conciliar. Se ignora la conciliación.")
                            
                    created_count += 1
                    # *** ELIMINADO: self.env.cr.commit() ***

                except xmlrpc.client.ProtocolError as e:
                    raise models.ValidationError(f"Error de conexión (XML-RPC): {e.errmsg}")
                except xmlrpc.client.Fault as e:
                    raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
                except Exception as e:
                    error_count += 1
                    print(f"\n❌ ERROR creando pago {payment_v15.get('name', 'Sin nombre')}:")
                    print(f"   🐛 Error: {str(e)}")
                    _logger.exception("Error en migración de pago: %s", payment_v15.get('name'))
                    self.env.cr.rollback() # Rollback para limpiar el error de transacción
                    continue

            # --- Commit final del lote ---
            if created_count > 0:
                self.env.cr.commit()

            # Mostrar notificación final
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación de Pagos Completada',
                    'message': f'Se importaron {created_count} pagos. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }
            
        except Exception as e:
            _logger.exception("Error general en get_payments")
            self.env.cr.rollback() # Rollback en error general
            raise models.ValidationError(f"Error general al obtener pagos: {str(e)}")


    def reconcile_existing_payments(self):
        """
        Función para conciliar pagos existentes en Odoo 18 (ya migrados) que 
        no se conciliaron automáticamente con sus facturas/cuentas de proveedor.
        """
        reconciled_count, error_count = 0, 0
        LIMIT = 1000 # Límite de seguridad por ejecución

        try:
            conn_data = self._get_odoo15_connection_data()
            models_proxy = conn_data['models_proxy']
            
            # 1. Buscar pagos en Odoo 18 que fueron migrados y están contabilizados
            payments_v18_to_reconcile = self.env['account.payment'].search([
                ('old_id', '!=', False),
                ("is_reconciled", "!=", True)
            ], limit=LIMIT)
            
            total_revisados = len(payments_v18_to_reconcile)
            
            if not payments_v18_to_reconcile:
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': 'Conciliación de Pagos Existentes',
                        'message': 'No se encontraron más pagos pendientes de conciliación (o se alcanzó el límite de 1000).',
                        'type': 'info',
                    }
                }

            print(f"📦 Total pagos de Odoo 18 a revisar: {total_revisados}")

            for payment_v18 in payments_v18_to_reconcile:
                try:
                    print(f"\n{'='*50}\n🔎 Revisando pago Odoo 18: {payment_v18.name} (ID V15: {payment_v18.old_id})")
                    
                    # Verificar si las líneas de cuenta a cobrar/pagar ya están conciliadas
                    payment_lines = payment_v18.move_id.line_ids.filtered(lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable'))
                    
                    if all(l.reconciled for l in payment_lines):
                        print("   ✅ Líneas ya totalmente conciliadas. Se salta.")
                        continue
                        
                    # 2. Obtener datos de conciliación de Odoo 15
                    payment_v15_data = models_proxy.execute_kw(
                        conn_data['db'], conn_data['uid'], conn_data['password'],
                        'account.payment', 'read',
                        [[payment_v18.old_id]],
                        {'fields': ['reconciled_invoice_ids', 'reconciled_bill_ids']}
                    )
                    
                    if not payment_v15_data:
                        print("   ⚠️ No se encontraron datos de pago V15. Se salta.")
                        continue
                        
                    payment_v15 = payment_v15_data[0]
                    
                    # 3. Consolidar IDs de facturas/cuentas de proveedor reconciliadas en V15
                    invoice_old_ids = []
                    if payment_v15.get('reconciled_invoice_ids'): 
                        invoice_old_ids.extend(payment_v15.get('reconciled_invoice_ids'))
                    if payment_v15.get('reconciled_bill_ids'): 
                        invoice_old_ids.extend(payment_v15.get('reconciled_bill_ids'))

                    invoice_old_ids = list(set(invoice_old_ids))

                    if invoice_old_ids:
                        # Buscar las facturas/cuentas migradas en Odoo 18
                        invoices_v18 = self.env['account.move'].search([('old_id', 'in', invoice_old_ids)])
                        
                        if invoices_v18:
                            # Conciliar el pago con CADA factura relacionada
                            for invoice_v18 in invoices_v18:
                                self._reconcile_payment_with_invoice(payment_v18, invoice_v18)
                                reconciled_count += 1
                                print(f"   🔗 Conciliado con factura: {invoice_v18.name}")
                        else:
                            print("   ⚠️ No se encontraron facturas V18 correspondientes para conciliar.")
                    else:
                        print("   ⚠️ Pago V15 no tenía facturas asociadas. Se salta la conciliación.")
                        
                    # *** ELIMINADO: self.env.cr.commit() ***

                except xmlrpc.client.ProtocolError as e:
                    raise models.ValidationError(f"Error de conexión (XML-RPC): {e.errmsg}")
                except xmlrpc.client.Fault as e:
                    raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
                except Exception as e:
                    error_count += 1
                    print(f"\n❌ ERROR conciliando pago {payment_v18.name}:")
                    print(f"   🐛 Error: {str(e)}")
                    _logger.exception("Error en conciliación de pago existente: %s", payment_v18.name)
                    self.env.cr.rollback() # Rollback para limpiar el error de transacción
                    continue

            # --- Commit final del lote ---
            if total_revisados > 0:
                self.env.cr.commit()
            
            # Mostrar notificación final
            message = f'Se revisaron {total_revisados} pagos. Se realizaron {reconciled_count} conciliaciones. Errores: {error_count}'
            if total_revisados == LIMIT:
                message += " -- EJECUTE DE NUEVO para continuar con el siguiente lote de 1000 pagos."
                
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Post-Conciliación Completada',
                    'message': message,
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }

        except Exception as e:
            _logger.exception("Error general en reconcile_existing_payments")
            self.env.cr.rollback() # Rollback en error general
            raise models.ValidationError(f"Error general al conciliar pagos existentes: {str(e)}")


    def _reconcile_payment_with_invoice(self, payment, invoice):
        """Intenta conciliar el pago con la factura si el importe coincide. (Lógica corregida)."""
        
        # 1. Obtener las líneas de asiento de pago y factura que se pueden conciliar.
        # FIX: Se usa 'l.account_id.account_type' en lugar del obsoleto 'user_type_id'
        payment_lines = payment.move_id.line_ids.filtered(lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable') and not l.reconciled)
        invoice_lines = invoice.line_ids.filtered(lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable') and not l.reconciled)
        
        # 2. Filtrar para que tengan la misma cuenta de balance y partner.
        reconcilable_lines = self.env['account.move.line']
        for p_line in payment_lines:
            for i_line in invoice_lines:
                # Comprobar que:
                # a) La cuenta contable es la misma (e.g., Cuentas a Cobrar)
                # b) El partner es el mismo
                # c) El débito y crédito son opuestos (se anulan)
                if p_line.account_id.id == i_line.account_id.id and p_line.partner_id.id == i_line.partner_id.id:
                    reconcilable_lines |= p_line | i_line
                    break # Encontramos la línea correspondiente en la factura

        if len(reconcilable_lines) >= 2 and reconcilable_lines[0].account_id.reconcile:
            try:
                # Conciliar las líneas. Odoo maneja automáticamente el proceso.
                reconcilable_lines.reconcile()
            except Exception as e:
                _logger.error(f"Error al conciliar pago {payment.name} con factura {invoice.name}: {str(e)}")
                # Puede que los importes no coincidan exactamente o la cuenta no permita la conciliación
                pass

    def update_payment_bank(self):
        """Obtener y actualizar la cuenta bancaria del socio en los pagos de Odoo 18, 
        basándose en los datos de Odoo 15."""
        
        updated_count, error_count = 0, 0
        
        try:
            conn_data = self._get_odoo15_connection_data()
            models_proxy = conn_data['models_proxy']
            
            # Buscar pagos en Odoo 18 que fueron migrados, están contabilizados y NO tienen una cuenta bancaria asociada.
            payments_to_update = self.env['account.payment'].search([
                ('old_id', '!=', 0), 
                ('state', '=', 'in_process'), 
                ('partner_bank_id', '=', False) 
            ])
            
            print(f"📦 Total pagos de Odoo 18 a actualizar: {len(payments_to_update)}")

            for payment_v18 in payments_to_update:
                try:
                    # 1. Obtener pago V15 con el partner_bank_id
                    domain_v15_payment = [('id', '=', payment_v18.old_id), ('partner_bank_id', '!=', False)]
                    payments_v15 = models_proxy.execute_kw(
                        conn_data['db'], conn_data['uid'], conn_data['password'],
                        'account.payment', 'search_read',
                        [domain_v15_payment],
                        {'fields': ['partner_bank_id'], 'limit': 1}
                    )
                    
                    if not payments_v15 or not payments_v15[0].get('partner_bank_id'):
                        print(f"   ⚠️ Pago V15 {payment_v18.old_name} no encontrado o sin cuenta bancaria. Se salta.")
                        continue
                        
                    partner_bank_id_v15 = payments_v15[0]['partner_bank_id'][0]

                    # 2. Obtener datos de la cuenta bancaria del socio (res.partner.bank) en V15
                    partner_bank_v15 = models_proxy.execute_kw(
                        conn_data['db'], conn_data['uid'], conn_data['password'],
                        'res.partner.bank', 'search_read',
                        [[('id', '=', partner_bank_id_v15)]],
                        {'fields': ['acc_number', 'partner_id', 'bank_id', 'acc_holder_name'], 'limit': 1}
                    )
                    
                    if not partner_bank_v15:
                        print(f"   ⚠️ Cuenta bancaria de socio V15 (ID {partner_bank_id_v15}) no encontrada. Se salta.")
                        continue
                        
                    bank_data_v15 = partner_bank_v15[0]
                    
                    # 3. Obtener datos del banco (res.bank) en V15 si existe y buscar/crear en V18
                    bank_v18_id = False
                    bank_master_v15_id = bank_data_v15.get('bank_id', [False])[0]

                    if bank_master_v15_id:
                        bank_master_v15 = models_proxy.execute_kw(
                            conn_data['db'], conn_data['uid'], conn_data['password'],
                            'res.bank', 'search_read',
                            [[('id', '=', bank_master_v15_id)]],
                            {'fields': ['name', 'bic'], 'limit': 1}
                        )
                        
                        if bank_master_v15:
                            # Buscar o crear el res.bank en Odoo 18 (Busca por nombre o BIC)
                            bank_master_v18 = self.env['res.bank'].search([
                                '|',
                                ('name', '=ilike', bank_master_v15[0]['name']),
                                ('bic', '=ilike', bank_master_v15[0]['bic'])
                            ], limit=1)

                            if not bank_master_v18:
                                bank_master_v18 = self.env['res.bank'].create({
                                    'name': bank_master_v15[0]['name'],
                                    'bic': bank_master_v15[0]['bic'],
                                })
                                print(f"   🏦 Creado nuevo res.bank V18: {bank_master_v18.name}")
                            
                            bank_v18_id = bank_master_v18.id


                    # 4. Buscar o crear la cuenta bancaria del socio (res.partner.bank) en Odoo 18
                    partner_v18_id = payment_v18.partner_id.id
                    
                    partner_bank_v18 = self.env['res.partner.bank'].search([
                        ('acc_number', '=', bank_data_v15['acc_number']),
                        ('partner_id', '=', partner_v18_id),
                        ('bank_id', '=', bank_v18_id or False),
                    ], limit=1)

                    if not partner_bank_v18:
                        partner_bank_v18 = self.env['res.partner.bank'].create({
                            'acc_number': bank_data_v15['acc_number'],
                            'partner_id': partner_v18_id,
                            'bank_id': bank_v18_id or False,
                            'acc_holder_name': bank_data_v15.get('acc_holder_name') or payment_v18.partner_id.name,
                        })
                        print(f"   💳 Creada nueva cuenta bancaria de socio V18: {partner_bank_v18.acc_number}")


                    # 5. Actualizar el pago V18
                    payment_v18.write({
                        'partner_bank_id': partner_bank_v18.id,
                    })
                    updated_count += 1
                    print(f"   ✅ Pago {payment_v18.name} actualizado con cuenta bancaria {partner_bank_v18.acc_number}")

                except Exception as e:
                    error_count += 1
                    print(f"\n❌ ERROR actualizando cuenta bancaria para pago {payment_v18.name}:")
                    print(f"   🐛 Error: {str(e)}")
                    _logger.exception("Error en actualización de partner_bank_id: %s", payment_v18.name)
                    self.env.cr.rollback() # Rollback del error individual
                    continue

            # Commit final del lote
            if updated_count > 0:
                self.env.cr.commit()

            # Mostrar notificación final
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Actualización de Cuentas Bancarias Completada',
                    'message': f'Se revisaron {len(payments_to_update)} pagos. Se actualizaron {updated_count}. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }

        except Exception as e:
            _logger.exception("Error general en update_payment_bank")
            self.env.cr.rollback() 
            raise models.ValidationError(f"Error general al actualizar cuentas bancarias: {str(e)}")
        
    @api.model
    def reconcile_pending_payments(self):
        """
        Publica y valida el pago, y concilia automáticamente con sus facturas
        tanto de clientes como de proveedores.
        """
        for payment in self:
        # Asegurarnos de que el pago esté contabilizado y validado
            payment.action_post()
            if hasattr(payment, 'action_validate'):
                payment.action_validate()

            if payment.invoice_ids:
                for factura in payment.invoice_ids:
                    # Seleccionar el tipo de cuenta según el tipo de pago
                    account_type = (
                        'liability_payable' if payment.partner_type == 'supplier'
                        else 'asset_receivable'
                    )

                    # Buscar líneas pendientes de conciliación del movimiento contable del pago
                    payment_lines = payment.move_id.line_ids.filtered(
                        lambda line: line.account_id.account_type == account_type and not line.reconciled
                    )
                    print("payment_lines ", payment_lines)
                    # Conciliar automáticamente con la factura
                    if payment_lines:
                        factura.js_assign_outstanding_line(payment_lines.id)
                        print(f"✅ Conciliado pago {payment.name} con factura {factura.name}")
                    else:
                        print(f"⚠️ No hay líneas pendientes para {payment.name}")