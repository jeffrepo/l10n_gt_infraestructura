# -*- coding: utf-8 -*-
from odoo import models, fields, api
import xmlrpc.client

class SaleOrder(models.Model):
    _inherit = 'sale.order'

    old_id = fields.Integer(string="Antiguo ID", copy=False, readonly=True)
    old_name = fields.Char(string="Referencia v15", copy=False, readonly=True)

    def get_sales(self):
        """Obtener órdenes de venta desde Odoo 15 y crearlas en Odoo 18 si no existen"""
        try:
            existing_ids = self.env['sale.order'].search([('old_id', '!=', 0)]).mapped('old_id')
            company = self.env.company
            if not all([company.link, company.username, company.password, company.db]):
                raise models.ValidationError("Complete los datos de conexión: Link, Base de datos, Usuario y Contraseña")

            link = company.link
            if not link.startswith(('http://', 'https://')):
                link = 'http://' + link

            # Conexión XML-RPC
            common = xmlrpc.client.ServerProxy(f'{link}/xmlrpc/2/common')
            uid = common.authenticate(company.db, company.username, company.password, {})
            if not uid:
                raise models.ValidationError("Error de autenticación con Odoo 15")

            models_proxy = xmlrpc.client.ServerProxy(f'{link}/xmlrpc/2/object')

            # Buscar las órdenes que no existen aún
            domain = [('id', 'not in', existing_ids)] if existing_ids else []
            fields_to_get = [
                'id', 'name', 'partner_id', 'user_id', 'team_id', 'client_order_ref',
                'date_order', 'validity_date', 'payment_term_id', 'fiscal_position_id', 'order_line'
            ]

            sales_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'sale.order', 'search_read', [domain],
                {'fields': fields_to_get}
            )

            created_count, error_count = 0, 0

            for so_v15 in sales_v15:
                try:
                    print(f"Procesando venta {so_v15.get('name')} (ID antiguo: {so_v15.get('id')})")

                    # ===================== PARTNER =====================
                    partner_id = False
                    if so_v15.get('partner_id'):
                        partner_id = self.env['res.partner'].search([('old_id', '=', so_v15['partner_id'][0])], limit=1)
                        if not partner_id:
                            partner_data = models_proxy.execute_kw(
                                company.db, uid, company.password,
                                'res.partner', 'search_read',
                                [[('id', '=', so_v15['partner_id'][0])]],
                                {'fields': ['name', 'email', 'vat', 'phone', 'street']}
                            )
                            if partner_data:
                                partner_id = self.env['res.partner'].create({
                                    'name': partner_data[0].get('name', 'Sin Nombre'),
                                    'email': partner_data[0].get('email'),
                                    'vat': partner_data[0].get('vat'),
                                    'phone': partner_data[0].get('phone'),
                                    'street': partner_data[0].get('street'),
                                    'old_id': so_v15['partner_id'][0],
                                })
                                self.env.cr.commit()

                    # ===================== USUARIO =====================
                    user_id = False
                    if so_v15.get('user_id'):
                        user_id = self.env['res.users'].search([('old_id', '=', so_v15['user_id'][0])], limit=1)
                        if not user_id:
                            user_data = models_proxy.execute_kw(
                                company.db, uid, company.password,
                                'res.users', 'search_read',
                                [[('id', '=', so_v15['user_id'][0])]],
                                {'fields': ['name', 'login', 'email']}
                            )
                            if user_data:
                                user_id = self.env['res.users'].create({
                                    'name': user_data[0].get('name', 'Sin nombre'),
                                    'login': user_data[0].get('login', f"user_{so_v15['user_id'][0]}@temp.com"),
                                    'email': user_data[0].get('email', f"user_{so_v15['user_id'][0]}@temp.com"),
                                    'old_id': so_v15['user_id'][0],
                                })
                                self.env.cr.commit()

                    # ===================== TÉRMINO DE PAGO =====================
                    payment_term_id = False
                    if so_v15.get('payment_term_id'):
                        payment_term_name = so_v15['payment_term_id'][1]
                        payment_term_id = self.env['account.payment.term'].search([('name', '=', payment_term_name)], limit=1)
                        if not payment_term_id:
                            payment_term_id = self.env['account.payment.term'].create({'name': payment_term_name})
                            self.env.cr.commit()

                    # ===================== POSICIÓN FISCAL =====================
                    fiscal_position_id = False
                    if so_v15.get('fiscal_position_id'):
                        fiscal_position_name = so_v15['fiscal_position_id'][1]
                        fiscal_position_id = self.env['account.fiscal.position'].search([('name', '=', fiscal_position_name)], limit=1)
                        if not fiscal_position_id:
                            fiscal_position_id = self.env['account.fiscal.position'].create({'name': fiscal_position_name})
                            self.env.cr.commit()

                    # ===================== LÍNEAS =====================
                    list_line = []
                    if so_v15.get('order_line'):
                        lines_v15 = models_proxy.execute_kw(
                            company.db, uid, company.password,
                            'sale.order.line', 'search_read',
                            [[('id', 'in', so_v15.get('order_line'))]],
                            {'fields': ['product_id', 'name', 'product_uom_qty', 'price_unit', 'tax_id']}
                        )
                        for line_v15 in lines_v15:
                            product_id = False
                            if line_v15.get('product_id'):
                                product_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'product.product', 'search_read',
                                    [[('id', '=', line_v15['product_id'][0])]],
                                    {'fields': ['product_tmpl_id']}
                                )
                                if product_v15:
                                    product_tmpl_v18 = self.env['product.template'].search(
                                        [('old_id', '=', product_v15[0]['product_tmpl_id'][0])],
                                        limit=1
                                    )
                                    product_id = product_tmpl_v18.product_variant_id.id if product_tmpl_v18 else False

                            taxes = []
                            if line_v15.get('tax_id'):
                                taxes_v15 = models_proxy.execute_kw(
                                    company.db, uid, company.password,
                                    'account.tax', 'search_read',
                                    [[('id', 'in', line_v15['tax_id'])]],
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
                                        self.env.cr.commit()
                                    taxes.append(tax_local.id)

                            list_line.append((0, 0, {
                                'product_id': product_id,
                                'name': line_v15.get('name'),
                                'product_uom_qty': line_v15.get('product_uom_qty', 0.0),
                                'price_unit': line_v15.get('price_unit', 0.0),
                                'tax_id': [(6, 0, taxes)] if taxes else False
                            }))

                    # ===================== CREAR ORDEN =====================
                    so_vals = {
                        'old_id': so_v15['id'],
                        'old_name': so_v15.get('name'),
                        'partner_id': partner_id.id if partner_id else False,
                        'user_id': user_id.id if user_id else False,
                        'client_order_ref': so_v15.get('client_order_ref'),
                        'date_order': so_v15.get('date_order'),
                        'validity_date': so_v15.get('validity_date'),
                        'payment_term_id': payment_term_id.id if payment_term_id else False,
                        'fiscal_position_id': fiscal_position_id.id if fiscal_position_id else False,
                        'order_line': list_line,
                    }

                    new_so = self.env['sale.order'].create(so_vals)
                    self.env.cr.commit()
                    created_count += 1
                    print(f"✅ Orden de venta creada: {new_so.name}")

                except Exception as so_error:
                    error_count += 1
                    self.env.cr.rollback()
                    print(f"❌ Error creando SO {so_v15.get('name', 'Sin nombre')}: {so_error}")
                    continue

            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación completada',
                    'message': f'Se importaron {created_count} órdenes de venta. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }

        except Exception as e:
            raise models.ValidationError(f"Error general al importar órdenes de venta: {str(e)}")
