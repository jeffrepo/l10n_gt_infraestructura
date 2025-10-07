# -*- coding: utf-8 -*-
from odoo import models, fields, api
import re
import xmlrpc.client

class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)
    old_name = fields.Char(string="Referencia v15", copy=False, readonly=True)

    def get_products(self):

        """Obtener órdenes de compra de Odoo 15 que no han sido creadas en esta base de datos"""
        try:
            order_already_created = self.env['purchase.order'].search([('old_id', '!=', False)]).mapped('old_id')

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

            domain = [('id', 'not in', order_already_created)] if order_already_created else []
            fields_to_get = [
                'id', 'name', 'partner_id', 'partner_ref', 'date_approve',
                'date_planned', 'user_id', 'origin', 'incoterm_id',
                'invoice_status', 'payment_term_id', 'fiscal_position_id', 'order_line'
            ]

            pos_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'purchase.order', 'search_read',
                [domain],
                {'fields': fields_to_get}
            )

            created_count = 0
            error_count = 0

            for index, po_v15 in enumerate(pos_v15):
                try:
                    print(f"\n{'='*50}")
                    print(f"📦 Procesando PO {index + 1}/{len(pos_v15)}: {po_v15.get('name')}")
                    print(f"{'='*50}")

                    # =========================
                    #  DEBUG DETALLADO - VERIFICAR ESTRUCTURA DE DATOS
                    # =========================
                    print(f"📋 Estructura completa de PO:")
                    for key, value in po_v15.items():
                        print(f"   {key}: {value} (tipo: {type(value)})")
                    
                    # =========================
                    #  RELACIONES PRINCIPALES CON MANEJO SEGURO
                    # =========================
                    partner_id = False
                    if po_v15.get('partner_id') and isinstance(po_v15['partner_id'], (list, tuple)) and len(po_v15['partner_id']) > 0:
                        print(f"👥 Procesando partner: {po_v15['partner_id']}")
                        partner_id = self.env['res.partner'].search([('old_id', '=', po_v15['partner_id'][0])], limit=1)
                        if not partner_id:
                            print("   🔍 Partner no encontrado, creando nuevo...")
                            partner_data = models_proxy.execute_kw(
                                company.db, uid, company.password,
                                'res.partner', 'search_read',
                                [[('id', '=', po_v15['partner_id'][0])]], 
                                {'fields': ['name', 'email', 'vat', 'phone', 'street']}
                            )
                            if partner_data:
                                partner_id = self.env['res.partner'].create({
                                    'name': partner_data[0].get('name', 'Partner Sin Nombre'),
                                    'email': partner_data[0].get('email'),
                                    'vat': partner_data[0].get('vat'),
                                    'phone': partner_data[0].get('phone'),
                                    'street': partner_data[0].get('street'),
                                    'old_id': po_v15['partner_id'][0],
                                })
                                print(f"   ✅ Partner creado: {partner_id.name}")
                            else:
                                print("   ⚠️ No se pudo obtener datos del partner")
                    else:
                        print("   ⚠️ Partner_id no válido o vacío")

                    user_id = False
                    if po_v15.get('user_id') and isinstance(po_v15['user_id'], (list, tuple)) and len(po_v15['user_id']) > 0:
                        print(f"👤 Procesando usuario: {po_v15['user_id']}")
                        user_id = self.env['res.users'].search([('old_id', '=', po_v15['user_id'][0])], limit=1)
                        if not user_id:
                            print("   🔍 Usuario no encontrado, creando nuevo...")
                            user_data = models_proxy.execute_kw(
                                company.db, uid, company.password,
                                'res.users', 'search_read',
                                [[('id', '=', po_v15['user_id'][0])]],
                                {'fields': ['name', 'login', 'phone', 'mobile', 'email']}
                            )
                            if user_data:
                                user_id = self.env['res.users'].create({
                                    'name': user_data[0].get('name', 'Usuario Sin Nombre'),
                                    'login': user_data[0].get('login', f"user_{po_v15['user_id'][0]}@temp.com"),
                                    'phone': user_data[0].get('phone'),
                                    'mobile': user_data[0].get('mobile'),
                                    'email': user_data[0].get('email', f"user_{po_v15['user_id'][0]}@temp.com"),
                                    'old_id': po_v15['user_id'][0],
                                })
                                print(f"   ✅ Usuario creado: {user_id.name}")
                            else:
                                print("   ⚠️ No se pudo obtener datos del usuario")
                    else:
                        print("   ⚠️ User_id no válido o vacío")

                    incoterm_id = False
                    if po_v15.get('incoterm_id') and isinstance(po_v15['incoterm_id'], (list, tuple)) and len(po_v15['incoterm_id']) > 1:
                        print(f"📦 Procesando incoterm: {po_v15['incoterm_id']}")
                        incoterm_name = po_v15['incoterm_id'][1]
                        incoterm_id = self.env['account.incoterms'].search([('name', '=', incoterm_name)], limit=1)
                        if not incoterm_id:
                            incoterm_id = self.env['account.incoterms'].create({'name': incoterm_name})
                            print(f"   ✅ Incoterm creado: {incoterm_name}")
                    else:
                        print("   ⚠️ Incoterm_id no válido o vacío")

                    payment_term_id = False
                    if po_v15.get('payment_term_id') and isinstance(po_v15['payment_term_id'], (list, tuple)) and len(po_v15['payment_term_id']) > 1:
                        print(f"💰 Procesando término de pago: {po_v15['payment_term_id']}")
                        payment_term_name = po_v15['payment_term_id'][1]
                        payment_term_id = self.env['account.payment.term'].search([('name', '=', payment_term_name)], limit=1)
                        if not payment_term_id:
                            payment_term_id = self.env['account.payment.term'].create({'name': payment_term_name})
                            print(f"   ✅ Término de pago creado: {payment_term_name}")
                    else:
                        print("   ⚠️ Payment_term_id no válido o vacío")

                    fiscal_position_id = False
                    if po_v15.get('fiscal_position_id') and isinstance(po_v15['fiscal_position_id'], (list, tuple)) and len(po_v15['fiscal_position_id']) > 1:
                        print(f"🏢 Procesando posición fiscal: {po_v15['fiscal_position_id']}")
                        fiscal_position_name = po_v15['fiscal_position_id'][1]
                        fiscal_position_id = self.env['account.fiscal.position'].search([('name', '=', fiscal_position_name)], limit=1)
                        if not fiscal_position_id:
                            fiscal_position_id = self.env['account.fiscal.position'].create({'name': fiscal_position_name})
                            print(f"   ✅ Posición fiscal creada: {fiscal_position_name}")
                    else:
                        print("   ⚠️ Fiscal_position_id no válido o vacío")

                    # =========================
                    #  LÍNEAS DE LA ORDEN CON MANEJO SEGURO
                    # =========================
                    list_line = []
                    if po_v15.get('order_line') and isinstance(po_v15['order_line'], list):
                        print(f"📝 Procesando {len(po_v15['order_line'])} líneas de orden")
                        
                        po_lines_v15 = models_proxy.execute_kw(
                            company.db, uid, company.password,
                            'purchase.order.line', 'search_read',
                            [[('id', 'in', po_v15.get('order_line', []))]],
                            {'fields': ['id', 'product_id', 'name', 'product_qty', 'price_unit', 'taxes_id', 'date_planned']}
                        )

                        print(f"   📥 Líneas obtenidas: {len(po_lines_v15)}")
                        
                        for line_index, line_v15 in enumerate(po_lines_v15):
                            print(f"   📄 Procesando línea {line_index + 1}: {line_v15.get('name', 'Sin nombre')}")
                            
                            product_id = False
                            if line_v15.get('product_id'):
                                product_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'product.product', 'search_read',
                                    [[('id', '=', line_v15.get('product_id')[0])]],
                                    {'fields': ['id', 'name', 'product_tmpl_id'], 'limit':1}
                                    
                                )
                                print("product_v15 ", product_v15)
                                if product_v15 != []:
                                    product_tmpl_v18 = self.env['product.template'].search([('old_id', '=', product_v15[0]['product_tmpl_id'][0])])
                                    print("product_tmpl_v18.product_variant_id ", product_tmpl_v18.product_variant_id, "\n\n\n")
                                    product_id = product_tmpl_v18.product_variant_id.id
                                    

                            taxes = []
                            if line_v15.get('taxes_id') and isinstance(line_v15['taxes_id'], list):
                                print(f"      🧾 Procesando {len(line_v15['taxes_id'])} impuestos")
                                taxes_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'account.tax', 'search_read',
                                    [[('id', 'in', line_v15.get('taxes_id', []))]],
                                    {'fields': ['name', 'amount', 'type_tax_use']}
                                )
                                for tax_v15 in taxes_v15:
                                    tax_local = self.env['account.tax'].search([
                                        ('amount', '=', tax_v15['amount']),
                                        ('type_tax_use', '=', tax_v15['type_tax_use'])
                                    ], limit=1)
                                    if not tax_local:
                                        tax_local = self.env['account.tax'].create({
                                            'name': tax_v15['name'],
                                            'amount': tax_v15['amount'],
                                            'type_tax_use': tax_v15['type_tax_use']
                                        })
                                        print(f"         ✅ Impuesto creado: {tax_v15['name']}")
                                    taxes.append(tax_local.id)
                            else:
                                print(f"      ⚠️ No hay impuestos en esta línea")

                            list_line.append((0, 0, {
                                'product_id': product_id,
                                # 'name': line_v15.get('name', 'Línea sin nombre'),
                                'product_qty': line_v15.get('product_qty', 0.0),
                                'price_unit': line_v15.get('price_unit', 0.0),
                                'taxes_id': [(6, 0, taxes)] if taxes else False,
                                'date_planned': line_v15.get('date_planned')
                            }))
                            print(f"      ✅ Línea {line_index + 1} procesada")
                    else:
                        print("   ⚠️ No hay líneas en esta orden o order_line no es una lista")

                    # =========================
                    #  CREAR LA ORDEN
                    # =========================
                    print("🏗️ Creando orden de compra...")
                    
                    po_vals = {
                        'old_id': po_v15['id'],
                        'old_name': po_v15.get('name', 'PO Sin Nombre'),
                        'partner_id': partner_id.id if partner_id else False,
                        'partner_ref': po_v15.get('partner_ref'),
                        'date_planned': po_v15.get('date_planned'),
                        'user_id': user_id.id if user_id else False,
                        'origin': po_v15.get('origin'),
                        'incoterm_id': incoterm_id.id if incoterm_id else False,
                        'payment_term_id': payment_term_id.id if payment_term_id else False,
                        'fiscal_position_id': fiscal_position_id.id if fiscal_position_id else False,
                        'order_line': list_line,
                    }

                    print("📋 Valores para crear PO:")
                    for key, value in po_vals.items():
                        if key != 'order_line':
                            print(f"   {key}: {value}")

                    new_po = self.env['purchase.order'].create(po_vals)
                    self.env.cr.commit()
                    created_count += 1
                    print(f"✅ Orden creada exitosamente: {new_po.name}")

                except Exception as po_error:
                    error_count += 1
                    print(f"❌ ERROR creando PO {po_v15.get('name', 'Sin nombre')}:")
                    print(f"   🐛 Tipo de error: {type(po_error).__name__}")
                    print(f"   📝 Mensaje: {str(po_error)}")
                    print(f"   📍 Posible ubicación del error:")
                    import traceback
                    traceback.print_exc()
                    self.env.cr.rollback()
                    continue

            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación Completada',
                    'message': f'Se importaron {created_count} órdenes de compra. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }

        except xmlrpc.client.ProtocolError as e:
            raise models.ValidationError(f"Error de conexión: {e.errmsg}")
        except xmlrpc.client.Fault as e:
            raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
        except Exception as e:
            raise models.ValidationError(f"Error general al obtener órdenes: {str(e)}")
