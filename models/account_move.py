# -*- coding: utf-8 -*-
from odoo import models, fields, api
import re
import xmlrpc.client

class AccountMove(models.Model):
    _inherit = 'account.move'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)
    old_name = fields.Char(string="Referencia v15", copy=False, readonly=True)

    def get_invoices(self):
        """Obtener facturas de Odoo 15 y crearlas inteligentemente en Odoo 18"""
        try:
            # Facturas ya migradas
            moves_already_created = self.env['account.move'].search([('old_id', '!=', False)]).mapped('old_id')
            limit = 500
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

            domain = [('id', 'not in', moves_already_created), ('move_type', 'in', ['in_invoice', 'out_invoice'])] if moves_already_created else [('move_type', 'in', ['in_invoice', 'out_invoice'])]
            fields_to_get = [
                'id', 'name', 'partner_id', 'ref', 'invoice_date', 'invoice_date_due',
                'partner_bank_id', 'date', 'invoice_payment_term_id', 'journal_id',
                'invoice_origin', 'invoice_line_ids', 'move_type', 'purchase_id',
                'invoice_user_id', 'amount_total', 'currency_id', 'state', 'fel_serie', 'fel_numero',
                'fel_numero_autorizacion', 'fel_documento_certificado'
            ]

            invoices_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'account.move', 'search_read',
                [domain],
                {'fields': fields_to_get, 'limit': limit}
            )

            error_count, created_count = 0, 0
            
            print(f"📦 Total facturas a procesar: {len(invoices_v15)}")
            
            for invoice_v15 in invoices_v15:
                try:
                    # print(f"Factura v15 {invoice_v15} \n\n")
                    
                    # Procesar líneas de factura
                    list_aml = []
                    if invoice_v15.get('invoice_line_ids'):
                        amls_v15 = models_proxy.execute_kw(
                            company.db, uid, company.password,
                            'account.move.line', 'search_read',
                            [[('id', 'in', invoice_v15.get('invoice_line_ids'))]],
                            {'fields': ['id', 'product_id', 'name', 'account_id', 'quantity', 'price_unit', 'tax_ids', 'discount']}
                        )
                        
                        for aml_v15 in amls_v15:
                            # print(f"   Línea: {aml_v15.get('name')}")
                            
                            # Buscar producto
                            product_id = False
                            if aml_v15.get('product_id'):
                                product_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'product.product', 'search_read',
                                    [[('id', '=', aml_v15.get('product_id')[0])]],
                                    {'fields': ['id', 'name', 'product_tmpl_id'], 'limit': 1}
                                )
                                if product_v15:
                                    product_tmpl_v18 = self.env['product.template'].search([('old_id', '=', product_v15[0]['product_tmpl_id'][0])])
                                    if product_tmpl_v18 and product_tmpl_v18.product_variant_id:
                                        product_id = product_tmpl_v18.product_variant_id.id
                                        # print(f"      Producto encontrado: {product_tmpl_v18.name}")

                            # Procesar impuestos
                            tax_ids = []
                            if aml_v15.get('tax_ids') and isinstance(aml_v15['tax_ids'], list):
                                taxes_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'account.tax', 'search_read',
                                    [[('id', 'in', aml_v15.get('tax_ids', []))]],
                                    {'fields': ['name', 'amount', 'type_tax_use', 'amount_type']}
                                )
                                for tax_v15 in taxes_v15:
                                    # Buscar impuesto por nombre y monto
                                    tax_local = self.env['account.tax'].search([
                                        ('amount', '=', tax_v15['amount']),
                                        ('type_tax_use', '=', tax_v15['type_tax_use'])
                                    ], limit=1)
                                    if not tax_local:
                                        # Crear impuesto si no existe
                                        tax_local = self.env['account.tax'].create({
                                            'name': tax_v15['name'],
                                            'amount': tax_v15['amount'],
                                            'type_tax_use': tax_v15['type_tax_use'],
                                            'amount_type': tax_v15.get('amount_type', 'percent')
                                        })
                                        # print(f"      ✅ Impuesto creado: {tax_v15['name']}")
                                    tax_ids.append(tax_local.id)

                            # Buscar cuenta contable
                            account_id = False
                            if aml_v15.get('account_id'):
                                account_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'account.account', 'search_read',
                                    [[('id', '=', aml_v15.get('account_id')[0])]],
                                    {'fields': ['code', 'name', 'user_type_id', 'reconcile'], 'limit': 1}
                                )
                                if account_v15:
                                    account_v18 = self.env['account.account'].search([('code', '=', account_v15[0].get('code'))], limit=1)
                                    if account_v18:
                                        account_id = account_v18.id
                                    else:
                                        # Crear cuenta si no existe
                                        user_type = self.env['account.account.type'].search([], limit=1)
                                        account_v18 = self.env['account.account'].create({
                                            'code': account_v15[0].get('code'),
                                            'name': account_v15[0].get('name'),
                                            'user_type_id': user_type.id,
                                            'old_id': account_v15[0].get('id'),
                                        })
                                        account_id = account_v18.id
                                        # print(f"      ✅ Cuenta creada: {account_v15[0].get('code')}")

                            # Preparar valores de la línea
                            line_vals = {
                                'name': aml_v15.get('name', ''),
                                'product_id': product_id,
                                'quantity': aml_v15.get('quantity', 0.0),
                                'price_unit': aml_v15.get('price_unit', 0.0),
                                'discount': aml_v15.get('discount', 0.0),
                                'tax_ids': [(6, 0, tax_ids)],
                            }
                            
                            if account_id:
                                line_vals['account_id'] = account_id
                                
                            list_aml.append((0, 0, line_vals))

                    # Buscar partner
                    partner_id = False
                    if invoice_v15.get('partner_id'):
                        partner_v18 = self.env['res.partner'].search([('old_id', '=', invoice_v15.get('partner_id')[0])], limit=1)
                        if partner_v18:
                            partner_id = partner_v18.id
                        else:
                            print(f"   ⚠️ Partner no encontrado: {invoice_v15.get('partner_id')[1]}")

                    # Buscar diario
                    journal_id = False
                    if invoice_v15.get('journal_id'):
                        journal_v15 = models_proxy.execute_kw(
                            company.db, uid, company.password,
                            'account.journal', 'search_read',
                            [[('id', '=', invoice_v15.get('journal_id')[0])]],
                            {'fields': ['code', 'name', 'type', 'code'], 'limit': 1}
                        )
                        # print(f"Journal v15 {journal_v15} \n")
                        journal_v18 = self.env['account.journal'].search([
                            '|',
                            ('old_id', '=', invoice_v15.get('journal_id')[0]),
                            ('code', '=', journal_v15[0].get('code'))
                        ], limit=1)
                        if journal_v18:
                            journal_id = journal_v18.id
                        else:
                            
                            journal_v18 = self.env['account.journal'].create({
                                'old_id': journal_v15[0].get('id'),
                                'type': journal_v15[0].get('type'),
                                'code': journal_v15[0].get('code'),
                                'name': journal_v15[0].get('name'),
                            })
                            journal_id = journal_v18.id
                            print(f"   ⚠️ Diario no encontrado: {invoice_v15.get('journal_id')[1]}")

                    # Determinar tipo de factura
                    move_type = 'in_invoice' if invoice_v15.get('move_type') == 'in_invoice' else 'out_invoice'

                    # Preparar valores de la factura
                    invoice_vals = {
                        'old_id': invoice_v15.get('id'),
                        'old_name': invoice_v15.get('name'),
                        'partner_id': partner_id,
                        'invoice_date': invoice_v15.get('invoice_date'),
                        'invoice_date_due': invoice_v15.get('invoice_date_due'),
                        'journal_id': journal_id,
                        'move_type': move_type,
                        'ref': invoice_v15.get('ref', ''),
                        'invoice_origin': invoice_v15.get('invoice_origin', ''),
                        'invoice_line_ids': list_aml,
                        'fel_serie':invoice_v15.get('fel_serie'),
                        'fel_numero':invoice_v15.get('fel_numero'),
                        'fel_numero_autorizacion':invoice_v15.get('fel_numero_autorizacion'),
                        'fel_documento_certificado':invoice_v15.get('fel_documento_certificado'),
                    }
                    # Crear factura en Odoo 18
                    invoice_v18 = self.env['account.move'].create(invoice_vals)
                    self.env.cr.commit()
                    if invoice_v15.get('state') == 'posted':
                        invoice_v18.action_post()
                    if invoice_v15.get('state') == 'cancel':
                        invoice_v18.button_cancel()
                    created_count += 1
                    print(f"   ✅ Factura creada: {invoice_v18.name}")

                except Exception as e:
                    error_count += 1
                    print(f"❌ ERROR creando factura {invoice_v15.get('name', 'Sin nombre')}:")
                    print(f"   🐛 Error: {str(e)}")
                    import traceback
                    traceback.print_exc()
                    self.env.cr.rollback()
                    continue

            # Mostrar notificación final
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación Completada',
                    'message': f'Se importaron {created_count} facturas. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }
            
        except xmlrpc.client.ProtocolError as e:
            raise models.ValidationError(f"Error de conexión: {e.errmsg}")
        except xmlrpc.client.Fault as e:
            raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
        except Exception as e:
            raise models.ValidationError(f"Error general al obtener facturas: {str(e)}")